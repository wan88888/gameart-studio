"""Read-only project releases and a durable, signed notification outbox."""

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from urllib.parse import urlsplit

import httpx
import providers
import storage
from database import assets, deliveries, jobs, mix_keys, reviews
from fastapi import HTTPException
from sqlalchemy import select


def callback():
    url = os.getenv("STUDIO_PLAYMIX_CALLBACK", "")
    parsed = urlsplit(url)
    if not parsed.hostname or parsed.username or parsed.password:
        return ""
    if parsed.scheme == "https" or (
        parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")
    ):
        return url
    return ""


def rotate(conn, root, project, enable):
    conn.execute(mix_keys.delete().where(mix_keys.c.id == project))
    conn.execute(
        deliveries.update()
        .where(deliveries.c.project == project, deliveries.c.status.in_(["queued", "sending"]))
        .values(status="revoked")
    )
    if not enable:
        return {}
    token = secrets.token_urlsafe(36)
    signing = secrets.token_urlsafe(36)
    conn.execute(
        mix_keys.insert().values(
            id=project,
            digest=hashlib.sha256(token.encode()).hexdigest(),
            secret=providers.cipher(root, True).encrypt(signing.encode()).decode(),
        )
    )
    return {"token": token, "signing": signing}


def authorize(conn, project, auth):
    expected = conn.scalar(select(mix_keys.c.digest).where(mix_keys.c.id == project))
    if (
        not auth
        or not expected
        or not hmac.compare_digest(expected, hashlib.sha256(auth.credentials.encode()).hexdigest())
    ):
        raise HTTPException(401, "需要该项目的 PlayMix 凭据")


def emit(conn, project, kind, **metadata):
    if not conn.scalar(select(mix_keys.c.id).where(mix_keys.c.id == project)):
        return
    uid = uuid.uuid4().hex
    stamp = int(time.time() * 1000)
    body = json.dumps(
        {"eventId": uid, "project": project, "event": kind, "time": stamp, **metadata}, separators=(",", ":")
    )
    conn.execute(
        deliveries.insert().values(
            id=uid,
            project=project,
            body=body,
            created=stamp,
            due=stamp,
            attempts=0,
            status="queued" if callback() else "recorded",
        )
    )


def dispatch(db, root):
    url = callback()
    if not url:
        return False
    now = int(time.time() * 1000)
    with db() as conn:
        item = (
            conn.execute(
                select(deliveries)
                .where(deliveries.c.status.in_(["queued", "sending"]), deliveries.c.due <= now)
                .order_by(deliveries.c.created)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            .mappings()
            .first()
        )
        if not item:
            return False
        ticket = deliveries.c.id == item["id"]
        secret = conn.scalar(select(mix_keys.c.secret).where(mix_keys.c.id == item["project"]))
        if not secret:
            conn.execute(deliveries.update().where(ticket).values(status="revoked"))
            return True
        attempts = item["attempts"] + 1
        if not conn.execute(
            deliveries.update()
            .where(ticket, deliveries.c.due <= now)
            .values(status="sending", attempts=attempts, due=now + 60000)
        ).rowcount:
            return False
    try:
        key = providers.cipher(root).decrypt(secret.encode())
        body = item["body"].encode()
        sig = hmac.new(key, str(now).encode() + b"." + body, "sha256").hexdigest()
        with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
            response = client.post(
                url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Studio-Time": str(now),
                    "X-Studio-Signature": sig,
                },
            )
            response.raise_for_status()
        status = "sent"
    except Exception:  # noqa: BLE001 - never expose delivery credentials in logs
        status = "failed" if attempts >= 5 else "queued"
    with db(True) as conn:
        conn.execute(
            deliveries.update()
            .where(ticket, deliveries.c.status == "sending")
            .values(status=status, due=now + 5000 * 2**attempts)
        )
    return True


def serve(db, root, stop):
    while not stop.is_set():
        try:
            if dispatch(db, root):
                continue
        except Exception:  # noqa: BLE001 - isolate transient outbox failures
            logging.getLogger(__name__).warning("PlayMix 事件队列暂时不可用，稍后重试")
        stop.wait(3)


def released(conn, project):
    approved = {}
    for asset, raw in conn.execute(
        select(reviews.c.asset, reviews.c.body).where(reviews.c.project == project).order_by(reviews.c.seq)
    ):
        approved[asset] = json.loads(raw)["verdict"] == "accepted"
    families = {}
    for a in conn.execute(
        select(assets)
        .where(assets.c.project == project, assets.c.trashed == 0)
        .order_by(assets.c.version.desc())
    ).mappings():
        if approved.get(a["id"]):
            families.setdefault(a["family"], a)
    return {a["id"]: a for a in families.values()}


DIRECTION_FILES = ("set.json", "stand.png", "walk.png", "stand_normal.png", "walk_normal.png")


def direction_folder(conn, root, project, uid):
    job = conn.execute(
        select(jobs.c.product, jobs.c.spec).where(
            jobs.c.project == project, jobs.c.asset == uid, jobs.c.status == "done"
        )
    ).first()
    if job and job.product and json.loads(job.spec).get("recipe", {}).get("tool") == "directions":
        return root / job.product / "figure"
    return None


def manifest(conn, root, project):
    records = []
    for uid, a in released(conn, project).items():
        path = storage.cached(root, root / (uid + ".png"))
        records.append(
            {
                **{
                    k: a[k]
                    for k in (
                        "id",
                        "name",
                        "family",
                        "version",
                        "kind",
                        "width",
                        "height",
                        "cols",
                        "rows",
                        "count",
                        "fps",
                        "timing",
                    )
                },
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
        folder = direction_folder(conn, root, project, uid)
        if folder:
            records[-1]["directions"] = {
                filename: hashlib.sha256(storage.cached(root, folder / filename).read_bytes()).hexdigest()
                for filename in DIRECTION_FILES
            }
    return {"schema": "studio.playmix.v1", "project": project, "assets": records}
