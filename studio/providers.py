"""Provider policy. Secrets are never stored on jobs or inherited by unrelated tools."""

import hashlib
import json
import os
import subprocess
import uuid
from collections import Counter
from pathlib import Path

import database
import forge
import storage
from cryptography.fernet import Fernet, InvalidToken
from database import jobs, providers, users
from sqlalchemy import select

registry = forge.native_models.capabilities


def choices():
    data = registry()
    return {
        f"{p}/{m}": record
        for p, entry in data["providers"].items()
        for m, record in entry["models"].items()
        if forge.model_policy(p, m, record)[0]
    }


def validate(image, video):
    for value, builtin, kind in ((image, forge.IMAGE_MODEL, "image"), (video, forge.MOTION_MODE, "video")):
        if value != builtin and choices().get(value, {}).get("kind") != kind:
            raise ValueError("模型不存在、类型不符或已停用")


def cipher(root, create=False):
    path = root / ".provider-master"
    secret = os.getenv("STUDIO_KEY_SECRET")
    if secret:
        try:
            return Fernet(secret.encode("ascii"))
        except (ValueError, UnicodeError) as e:
            raise ValueError("STUDIO_KEY_SECRET 格式不正确") from e
    if create and not path.exists():
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(Fernet.generate_key())
        except FileExistsError:
            pass
    if not path.is_file():
        raise ValueError("密钥加密文件缺失，请恢复备份或重新配置")
    return Fernet(path.read_bytes())


def configure(conn, root, name, body):
    if name not in registry()["providers"]:
        raise ValueError("供应商不存在")
    key = body.get("key", "").strip()
    existing = (
        conn.execute(select(providers).where(providers.c.id == name).with_for_update()).mappings().first()
    )
    if body.get("remove"):
        conn.execute(providers.delete().where(providers.c.id == name))
        return
    if key:
        if not 8 <= len(key) <= 2048 or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError("密钥格式不正确，请检查内容与空格")
        encrypted = cipher(root, True).encrypt(key.encode()).decode()
    elif existing:
        encrypted = existing["encrypted"]
    else:
        raise ValueError("请先填写 API Key")
    values = {
        "encrypted": encrypted,
        "remaining": body["remaining"],
        "editors": body["editors"],
        "generation": uuid.uuid4().hex,
    }
    if existing:
        conn.execute(providers.update().where(providers.c.id == name).values(**values))
    else:
        conn.execute(providers.insert().values(id=name, **values))


def allowed(row, role):
    return bool(row and row["remaining"] > 0 and (role == "admin" or role == "editor" and row["editors"]))


def catalog(conn, role):
    saved = {
        row["id"]: row
        for row in conn.execute(select(providers.c.id, providers.c.remaining, providers.c.editors)).mappings()
    }
    return {
        p: {
            "id": p,
            "name": entry["label"],
            "configured": p in saved,
            "enabled": allowed(saved.get(p), role),
            "remaining": saved[p]["remaining"] if p in saved else 0,
            "editors": bool(p in saved and saved[p]["editors"]),
            "kinds": entry["kinds"],
            "directUpload": p == "xai" and os.getenv("STUDIO_XAI_UPLOAD") == "1",
        }
        for p, entry in registry()["providers"].items()
    }


def active(spec):
    if spec.get("mode") == "atelier":
        return forge.IMAGE_MODEL if spec["recipe"]["codex"] else None
    if spec.get("mode") in ("map", "video", "fx") or not spec.get("kind"):
        return None
    if spec["kind"] == "animation" and spec.get("videoModel", forge.MOTION_MODE) != forge.MOTION_MODE:
        return spec["videoModel"]
    return spec.get("imageModel", forge.IMAGE_MODEL)


def paid(spec):
    model = active(spec)
    return model if model != forge.IMAGE_MODEL else None


def authorize(conn, specs, confirmed, actor):
    if Counter(confirmed) != Counter(paid(s) for s in specs if paid(s)):
        raise ValueError("请逐项确认付费模型和请求次数")
    counts = Counter()
    for spec in specs:
        model = paid(spec)
        if not model:
            continue
        if model not in choices():
            raise ValueError("模型不存在或已停用，请重新选择模型")
        if not actor or model not in confirmed:
            raise ValueError("请明确确认本次付费模型和请求次数")
        name = model.split("/", 1)[0]
        row = conn.execute(select(providers).where(providers.c.id == name)).mappings().first()
        counts[name] += 1
        if not allowed(row, actor["role"]) or row["remaining"] < counts[name]:
            raise ValueError("该供应商未配置、权限不足或剩余请求次数不够")
        spec["payment"] = {"generation": row["generation"], "user": actor["id"], "model": model}


def check_references(spec, has_reference):
    model = paid(spec)
    if not model or choices()[model]["kind"] != "image":
        return
    limits = choices()[model]["image"]
    count = (
        2
        if spec["kind"] == "animation"
        else int(has_reference) + int(bool(spec.get("cells")) or spec["mode"] == "sequence")
    )
    if spec.get("production", {}).get("style", {}).get("reference"):
        count += 1
    if not count and not limits.get("generate"):
        raise ValueError("该模型只支持参考图编辑，请上传图片或选择其他模型")
    if count > limits["refs_max"]:
        raise ValueError(f"该模型最多支持 {limits['refs_max']} 张参考图，本次需要 {count} 张（含布局引导图）")


def reserve(folder, model):
    """Consume one allowance just before dispatch, including ambiguous network failures."""
    root = folder.parent.parent
    name = model.split("/", 1)[0]
    with database.transaction(root, True) as conn:
        job = (
            conn.execute(
                select(jobs)
                .where(
                    jobs.c.id == folder.parent.name, jobs.c.status == "running", jobs.c.cancel_requested == 0
                )
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if not job:
            raise ValueError("任务未运行或已申请停止")
        spec = json.loads(job["spec"])
        auth = spec.get("payment", {})
        if paid(spec) != model or auth.get("model") != model:
            raise ValueError("付费模型与任务授权不一致")
        actor = auth["user"]
        role = (
            "admin"
            if actor == "local" and os.getenv("STUDIO_TEAM") != "1"
            else conn.scalar(select(users.c.role).where(users.c.id == actor))
        )
        row = (
            conn.execute(select(providers).where(providers.c.id == name).with_for_update()).mappings().first()
        )
        if not allowed(row, role) or row["generation"] != auth["generation"]:
            raise ValueError("密钥、额度或权限已变更，请重新确认任务")
        try:
            key = cipher(root).decrypt(row["encrypted"].encode()).decode()
        except InvalidToken as e:
            raise ValueError("无法解密，请检查工作区加密文件") from e
        conn.execute(
            providers.update().where(providers.c.id == name).values(remaining=providers.c.remaining - 1)
        )
    return key


def route(folder, model, refs, size="", seconds=0, dry=False, omni=None):
    """Call the native route layer via a dedicated process with one provider and one model."""
    from workflows import record

    capability = choices().get(model)
    if not capability:
        raise ValueError("模型不存在或已停用，请重新选择模型")
    kind = capability["kind"]
    target = None
    if kind == "video" and model.startswith("xai/") and os.getenv("STUDIO_XAI_UPLOAD") == "1":
        target = storage.xai_target()
    key = "studio-dry-run-placeholder" if dry else reserve(folder, model)
    payload = {
        "model": model,
        "refs": list(map(str, refs)),
        "size": size,
        "seconds": seconds,
        "omni": omni,
        "folder": str(folder),
        "key": key,
        "dry": dry,
        "uploadUrl": target,
    }
    try:
        result = subprocess.run(
            [str(forge.LAUNCHER), str(Path(__file__).with_name("paid_route.py"))],
            input=json.dumps(payload),
            cwd=forge.ROOT,
            text=True,
            capture_output=True,
            timeout=690,
            check=False,
            env={
                k: v
                for k, v in os.environ.items()
                if k in {"HOME", "PATH", "LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE"}
            },
        )
    except subprocess.TimeoutExpired as e:
        raise ValueError("供应商请求超时，可能已经扣费，请先核查账单") from e
    if result.returncode:
        raise ValueError(
            "供应商未接受该模型或输入，请核查模型权限、参数及额度"
            if result.returncode == 3
            else "付费生成未完成，请检查供应商密钥、网络和账单，未切换其他模型"
        )
    try:
        data = json.loads(result.stdout.splitlines()[-1])
    except (ValueError, IndexError) as e:
        raise ValueError("未取得有效模型回执") from e
    name, ident = model.split("/", 1)
    if (
        data.get("status") != ("dry-run" if dry else "ok")
        or data.get("route") != "api:" + name
        or data.get("model") != ident
        or data.get("kind") != kind
    ):
        raise ValueError("回执与选定的供应商或模型不一致")
    receipt = {
        k: data[k]
        for k in ("route", "kind", "model", "estimateUsd", "durationUsed", "lastFrameUsed")
        if k in data
    }
    if model == forge.OMNI:
        receipt["resolution"] = (omni or {}).get("resolution", "720p")
        if "crop" in data:
            receipt["crop"] = {key: data["crop"][key] for key in ("x", "y", "width", "height")}
    if dry:
        return None, receipt
    path = Path(data["artifact"]).resolve()
    if (
        not path.is_relative_to((folder / "result").resolve())
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != data.get("sha256")
    ):
        raise ValueError("生成文件与回执不匹配")
    record("generate2dmedia", "route_media.py", kind)
    return path, {**receipt, "sha256": data["sha256"]}
