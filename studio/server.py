"""Studio application services shared by the FastAPI host and the Forge worker."""

import base64
import json
import os
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path

import access
import database
import forge
import jobs as orders
import media
import playmix
import production
import storage
import timing
from database import assets, jobs, projects
from sqlalchemy import select

ROOT = media.ROOT
WEB = ROOT / "studio/dist"
DATA = Path(os.getenv("STUDIO_DATA") or ROOT / "outputs/workbench").resolve()
PORT = int(os.environ.get("STUDIO_PORT", "8765"))
READY = threading.Event()


def db(write=False):
    return database.transaction(DATA, write)


def insert(
    conn,
    name,
    kind,
    result,
    parent=None,
    prompt="",
    source="import",
    fps=10,
    project="default",
    author="",
    origin="",
    track=None,
):
    im, cols, rows, count = result
    track = timing.normalize(track, count, fps) if track is not None else None
    uid = uuid.uuid4().hex
    group = parent or uid
    old = None
    if parent:
        old = (
            conn.execute(
                select(assets)
                .where(assets.c.family == parent, assets.c.project == project, assets.c.trashed == 0)
                .order_by(assets.c.version.desc())
                .limit(1)
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if not old:
            raise ValueError("原素材不存在")
    im.save(DATA / f"{uid}.png")
    thumb = im.copy()
    thumb.thumbnail((512, 420))
    thumb.save(DATA / f"{uid}.webp", quality=90)
    for ext in ("png", "webp"):
        storage.publish(DATA, DATA / f"{uid}.{ext}")
    conn.execute(
        assets.insert().values(
            id=uid,
            family=group,
            version=old["version"] + 1 if old else 1,
            name=name[:64],
            kind=kind,
            width=im.width,
            height=im.height,
            cols=cols,
            rows=rows,
            count=count,
            fps=fps,
            timing=track,
            star=old["star"] if old else 0,
            folder=old["folder"] if old else "",
            tags=old["tags"] if old else "",
            author=author,
            origin=origin or (old["origin"] if old else ""),
            source=source,
            prompt=prompt,
            created=int(time.time() * 1000),
            project=project,
        )
    )
    return uid


def recover(conn):
    conn.execute(
        jobs.update()
        .where(jobs.c.status == "running")
        .values(status="failed", stage="", error="服务重启，任务已中断，请检查结果后再重试。")
    )


def distributed():
    return bool(os.getenv("STUDIO_REDIS_URL"))


def setup():
    DATA.mkdir(parents=True, exist_ok=True)
    database.migrate(DATA)
    with db(True) as conn:
        access.bootstrap(conn)
        if not distributed():
            recover(conn)
        if not conn.scalar(select(assets.c.id).limit(1)):
            examples = [
                ("森林游侠", "character"),
                ("风车山谷", "scene"),
                ("生命药水", "item"),
                ("星环爆发", "effect"),
                ("冰晶幼龙", "character"),
                ("秘藏宝箱", "item"),
            ]
            sheet = media.read((ROOT / "src/v040/fox-new-sheet-4x.png").read_bytes())
            insert(conn, "小狐狸 · 动作序列", "animation", (sheet, 8, 1, 8), source="sample")
            jump = media.read((ROOT / "studio/public/art/jump.webp").read_bytes())
            insert(conn, "薄荷史莱姆 · 跳跃", "animation", (jump, 3, 2, 6), source="sample", fps=6)
            for i, (name, kind) in reversed(list(enumerate(examples))):
                im = media.read((ROOT / f"studio/public/art/sample-{i}.webp").read_bytes())
                insert(conn, name, kind, (im, 1, 1, 1), source="sample")


def logged_in():
    try:
        result = subprocess.run(
            ["codex", "login", "status"], capture_output=True, text=True, timeout=6, check=False
        )
        return result.returncode == 0 and "chatgpt" in (result.stdout + result.stderr).lower()
    except (OSError, subprocess.TimeoutExpired):
        return False


def enqueue(conn, data, project="default", actor=None):
    return orders.enqueue(conn, data, DATA, logged_in, project, actor)


class Cancelled(Exception):
    pass


def process_next():
    with db(True) as conn:
        # One generator per installation. A locked head prevents duplicate claims.
        job = (
            conn.execute(
                select(jobs)
                .where(jobs.c.status.in_(("queued", "running")))
                .order_by((jobs.c.status == "running").desc(), jobs.c.created, jobs.c.position, jobs.c.id)
                .limit(1)
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if not job or job["status"] == "running":
            return False
        uid = job["id"]
        current = jobs.c.id == uid
        if job["parent"]:
            parent = (
                conn.execute(
                    select(jobs).where(jobs.c.id == job["parent"], jobs.c.project == job["project"])
                )
                .mappings()
                .first()
            )
            if not parent or parent["status"] != "done":
                playmix.emit(conn, job["project"], "job.failed", job=uid)
                conn.execute(
                    jobs.update()
                    .where(current)
                    .values(status="failed", stage="blocked", error="角色未完成，请先重试同批角色。")
                )
                return True
        conn.execute(jobs.update().where(current).values(status="running", stage="准备素材"))

    timeline = [{"label": "准备素材", "time": int(time.time() * 1000)}]

    def stage(label, preview=""):
        timeline.append({"label": label, "time": int(time.time() * 1000), "preview": preview})
        with db(True) as conn:
            if not conn.execute(
                jobs.update()
                .where(current, jobs.c.cancel_requested == 0)
                .values(stage=label, timeline=json.dumps(timeline, ensure_ascii=False))
            ).rowcount:
                raise Cancelled()

    try:
        master = None
        original = json.loads(job["spec"])
        (DATA / uid).mkdir(exist_ok=True)
        if original.get("mode") == "video":
            storage.cached(DATA, DATA / uid / "input")
        elif original.get("hasReference"):
            storage.cached(DATA, DATA / uid / "reference.png")
        if job["parent"]:
            shutil.copyfile(
                storage.cached(DATA, DATA / (parent["asset"] + ".png")), DATA / uid / "reference.png"
            )
            if parent["product"]:
                candidate = storage.product(DATA, parent["product"]) / "master"
                if (candidate / "master.json").is_file():
                    master = candidate
        spec = orders.normalize(original, orders.PREFERENCES)
        if "production" in original:
            spec["production"] = original["production"]
        result, source, product = orders.produce(DATA, job, spec, stage, logged_in, master)
        stage("发布资源与入库")
        storage.publish(DATA, DATA / product)
        with db(True) as conn:
            if conn.scalar(select(jobs.c.cancel_requested).where(current).with_for_update()):
                raise Cancelled()
            manifest = forge.load(DATA / product / "asset.json")
            asset = insert(
                conn,
                job["name"],
                job["kind"],
                result,
                parent=spec.get("production", {}).get("family"),
                prompt=manifest["prompt"],
                source=source,
                fps=spec["fps"],
                track=manifest.get("timing"),
                project=job["project"],
                author=original.get("author", ""),
                origin=(parent["asset"] if job["parent"] else original.get("origin", "")),
            )
            conn.execute(
                jobs.update()
                .where(current)
                .values(
                    status="done",
                    stage="",
                    asset=asset,
                    product=product,
                    qc=forge.load(DATA / product / "workflow.json")["qc"],
                )
            )
            playmix.emit(conn, job["project"], "job.done", job=uid, asset=asset, assetKind=job["kind"])
    except Exception as exc:  # noqa: BLE001 - isolate individual Forge failures
        with db(True) as conn:
            if isinstance(exc, Cancelled) or conn.scalar(select(jobs.c.cancel_requested).where(current)):
                conn.execute(
                    jobs.update().where(current).values(status="cancelled", stage="", cancel_requested=0)
                )
            else:
                traceback.print_exc()
                playmix.emit(conn, job["project"], "job.failed", job=uid)
                conn.execute(jobs.update().where(current).values(status="failed", error=str(exc)[:500]))
    return True


def work(stop):
    while not stop.is_set():
        READY.wait(10)
        READY.clear()
        if stop.is_set():
            return
        try:
            with db() as conn:
                queued = conn.scalar(select(jobs.c.id).where(jobs.c.status == "queued").limit(1))
            if not queued:
                continue
            if distributed():
                from worker import drain

                drain.delay()
            else:
                while not stop.is_set() and process_next():
                    pass
        except Exception:  # noqa: BLE001 - retry broker or database outages
            traceback.print_exc()


def change(conn, endpoint, data, project="default", actor=None):
    match = (jobs.c.id == data.get("id")) & (jobs.c.project == project)
    if endpoint == "review":
        verdict = data["verdict"]
        if verdict not in ("accepted", "revise", "pending"):
            raise ValueError("审核状态无效")
        job = conn.execute(select(jobs).where(match, jobs.c.status == "done")).mappings().first()
        if (
            not job
            or not job["product"]
            or not storage.cached(DATA, DATA / job["product"] / "workflow.json").is_file()
        ):
            raise ValueError("当前资源没有可审核的生产记录")
        return production.review(conn, project, job["asset"], verdict, str(data.get("note", "")), "", actor)
    if endpoint == "generate":
        return enqueue(conn, data, project, actor)
    if endpoint == "save":
        im = media.read(media.decode(data["source"]))
        kind = data["kind"]
        if kind not in {*media.KINDS, "sheet", "image"}:
            raise ValueError("请选择素材类型")
        if data.get("origin"):
            production.asset_row(conn, project, data["origin"])
        name = str(data["name"]).strip() or "未命名素材"
        uid = insert(
            conn,
            name,
            kind,
            (im, *media.grid(data, im)),
            parent=data.get("family"),
            origin=data.get("origin", ""),
            author=(actor or {}).get("name", ""),
            fps=media.bounded(data.get("fps", 10), 1, 30),
            track=data.get("timing"),
            project=project,
        )
        return {"id": uid}
    if endpoint in ("star", "trash", "restore"):
        if endpoint == "trash":
            for aid in conn.scalars(
                select(assets.c.id)
                .where(assets.c.project == project, assets.c.family == data["family"])
                .with_for_update()
            ):
                events = production.history(conn, project, aid)
                if events and events[-1]["verdict"] == "accepted":
                    raise ValueError("该素材有已确认的版本，请先撤销审核")
        values = (
            {"star": 1 - assets.c.star} if endpoint == "star" else {"trashed": int(endpoint == "trash")}
        )
        if not conn.execute(
            assets.update()
            .where(assets.c.family == data["family"], assets.c.project == project)
            .values(**values)
        ).rowcount:
            raise ValueError("当前项目中找不到该素材")
        return {}
    if endpoint == "cancel":
        status = conn.scalar(select(jobs.c.status).where(match).with_for_update())
        if status == "queued":
            conn.execute(jobs.update().where(match).values(status="cancelled"))
        elif status == "running":
            conn.execute(
                jobs.update().where(match).values(cancel_requested=1, stage="正在停止，等待当前步骤结束")
            )
        else:
            raise ValueError("任务已结束")
        return {}
    if endpoint == "retry":
        return orders.retry(conn, data["id"], project, actor, data.get("paidModels", []))
    if endpoint == "preferences":
        return orders.preferences(conn, data)
    if endpoint == "projects":
        name = data["name"].strip()
        if not 1 <= len(name) <= 48 or conn.scalar(select(projects.c.id).where(projects.c.name == name)):
            raise ValueError("请使用未被占用的项目名称，最多 48 字")
        uid = uuid.uuid4().hex
        conn.execute(projects.insert().values(id=uid, name=name))
        return {"id": uid}
    raise ValueError("未知操作")


def as_url(raw):
    return "data:image/png;base64," + base64.b64encode(raw).decode()
