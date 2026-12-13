"""Validated work orders, artifact packages and the serial generator."""

import json
import re
import shutil
import time
import uuid
import zipfile

import forge
import media
import motion
import world
from PIL import Image, ImageOps

LOCAL = {"map", "video", "fx"}
MODES = {"scene": ("ai", "map"), "animation": ("ai", "video"), "effect": ("sequence", "fx", "ai")}
PREFERENCES = {
    "imageModel": forge.IMAGE_MODEL,
    "videoModel": forge.MOTION_MODE,
    "effects": "sequence",
    "fps": 10,
}


def schema(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY, config TEXT)")
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
    for col in ("batch", "parent", "stage", "product"):
        if col not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")


def preferences(conn, update=None):
    if update is not None:
        forge.check_models(update["imageModel"], update["videoModel"])
        if update["effects"] not in MODES["effect"]:
            raise ValueError("请选择支持的特效方式")
        cfg = {k: update[k] for k in PREFERENCES}
        cfg["fps"] = media.bounded(cfg["fps"], 4, 24)
        conn.execute("INSERT OR REPLACE INTO preferences VALUES(1,?)", (json.dumps(cfg),))
    row = conn.execute("SELECT config FROM preferences WHERE id=1").fetchone()
    return json.loads(row[0]) if row else PREFERENCES.copy()


def normalize(item, config):
    spec = {
        k: str(item.get(k, "")).strip()[:1200]
        for k in ("kind", "name", "view", "style", "prompt", "action", "size")
    }
    kind = spec["kind"]
    if kind not in media.KINDS or spec["size"] not in media.SIZES:
        raise ValueError("生成类型或尺寸无效")
    for k in ("imageModel", "videoModel"):
        spec[k] = item.get(k, config[k])
    forge.check_models(spec["imageModel"], spec["videoModel"])
    mode = item.get("mode", config["effects"] if kind == "effect" else "ai")
    if mode not in MODES.get(kind, ("ai",)):
        raise ValueError("生成方式与素材类型不匹配")
    spec["mode"] = mode
    spec["fps"] = 20 if mode == "fx" else media.bounded(item.get("fps", config["fps"]), 4, 24)
    if kind == "animation":
        if spec["action"] not in motion.ACTIONS:
            raise ValueError("请选择有效动作")
        spec["findCycle"] = item.get("findCycle") is True
        spec["keyMode"] = item.get("keyMode", "auto")
        if spec["keyMode"] not in ("auto", "none"):
            raise ValueError("抠图参数无效")
    if kind == "animation" or mode == "sequence":
        spec["size"] = "1536x1024"
    if kind == "effect":
        if not spec["view"]:
            spec["view"] = motion.FX[0]
        if mode == "fx":
            spec["intensity"] = media.bounded(item.get("intensity", 16), 4, 40)
            color = item.get("color", "#ff7538")
            if not re.fullmatch("#[a-fA-F0-9]{6}", color) or spec["view"] not in motion.FX:
                raise ValueError("特效颜色或类型无效")
            spec["color"] = color
    if kind == "scene":
        if spec["view"] == "无缝地形":
            spec["size"] = "1024x1024"
        if spec["view"] in ("俯视地图", "等距场景"):
            spec["cells"] = world.layout(spec["size"], item.get("cells", ""))[2]
        elif mode == "map" and spec["view"] != "无缝地形":
            raise ValueError("请先选择地图或地形")
    return spec


def enqueue(conn, data, root, logged_in):
    items = data["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 12:
        raise ValueError("一次可提交 1 至 12 个任务")
    config = preferences(conn)
    specs = [normalize(it, config) for it in items]
    if any(s["mode"] not in LOCAL for s in specs) and not logged_in():
        raise ValueError("请先在本机使用 ChatGPT 登录 Codex")
    reference = media.read(media.decode(data["reference"])) if data.get("reference") else None
    video = media.decode(data["video"]) if data.get("video") else None
    batch = uuid.uuid4().hex if len(items) > 1 or data.get("batch") else ""
    specs.sort(key=lambda s: s["kind"] != "character")
    parent = ""
    ids = []
    for spec in specs:
        uid = uuid.uuid4().hex
        kind, mode = spec["kind"], spec["mode"]
        if mode == "video" and (len(items) != 1 or not video):
            raise ValueError("请单独上传一段动作视频")
        if mode == "map" and not reference:
            raise ValueError("请上传地图底图")
        if kind == "character" and not parent:
            parent = uid
        linked = parent if kind == "animation" and mode == "ai" else ""
        if kind == "animation" and mode == "ai" and not (reference or linked):
            raise ValueError("请上传角色图或在同批次生成角色")
        if not spec["prompt"] and reference is None and mode not in LOCAL and not linked:
            raise ValueError("请输入描述或选择参考图")
        name = spec["name"][:48] or spec["prompt"][:16] or media.KINDS[kind]
        ids.append(uid)
        conn.execute(
            """INSERT INTO jobs(id,name,kind,spec,status,error,created,batch,parent)
                        VALUES(?,?,?,?,'queued','',?,?,?)""",
            (uid, name, kind, json.dumps(spec, ensure_ascii=False), int(time.time() * 1000), batch, linked),
        )
    for uid, spec in zip(ids, specs, strict=True):
        folder = root / uid
        folder.mkdir()
        if reference and spec["mode"] not in ("video", "fx") and not (spec["kind"] == "animation" and parent):
            reference.save(folder / "reference.png")
        if spec["mode"] == "video":
            (folder / "input").write_bytes(video)
    return {"ids": ids, "batch": batch}


def retry(conn, uid):
    row = conn.execute("SELECT status FROM jobs WHERE id=?", (uid,)).fetchone()
    if not row or row[0] not in ("failed", "cancelled"):
        raise ValueError("该任务无法重试")
    conn.execute("UPDATE jobs SET status='queued',error='',stage='' WHERE id=?", (uid,))
    conn.execute(
        "UPDATE jobs SET status='queued',error='',stage='' WHERE parent=? AND status='failed' AND stage='blocked'",
        (uid,),
    )
    return {"ids": [uid]}


def produce(root, job, spec, stage, logged_in):
    folder = root / job["id"]
    mode = spec["mode"]
    kind = spec["kind"]
    out = folder / uuid.uuid4().hex
    out.mkdir()
    if mode not in LOCAL and not logged_in():
        raise ValueError("请使用 ChatGPT 登录本机 Codex")
    if (folder / "reference.png").exists():
        shutil.copyfile(folder / "reference.png", out / "reference.png")
    deliver = out / "deliver"
    deliver.mkdir()
    if mode == "fx":
        stage("烘焙粒子与运行时")
        frames = motion.fx(spec, deliver)
    elif mode == "video":
        stage("视频抽帧与抠图")
        (out / "input").hardlink_to(folder / "input")
        frames = motion.video(spec, out)
    elif mode == "map":
        stage("读取已有底图")
        im = media.read((out / "reference.png").read_bytes())
        result = (
            ImageOps.fit(im, tuple(map(int, spec["size"].split("x"))), method=Image.Resampling.LANCZOS),
            1,
            1,
            1,
        )
    else:
        stage("Codex 生成中")
        if spec.get("cells"):
            world.guide(spec, out)
        result = media.generate(spec, out)
        if kind == "animation" or mode == "sequence":
            frames = list(media.slices(*result))
    if kind == "scene":
        stage("地形、碰撞与导航校验" if spec.get("cells") else "处理场景")
        result = world.build(result[0], spec, deliver)
    if kind == "animation" or mode in ("fx", "sequence"):
        stage("整理帧、校验与导出")
        result = motion.package(frames, spec, deliver)
    stage("保存资源包")
    image, cols, rows, count = result
    source = {"map": "existing", "fx": "code", "video": "video"}.get(mode, "codex-cli")
    image.save(deliver / "asset.png")
    if count > 1:
        gif, _ = media.export(
            image, {"cols": cols, "rows": rows, "count": count, "fps": spec["fps"], "op": "gif"}
        )
        (deliver / "preview.gif").write_bytes(gif)
    write_manifest = {
        "name": job["name"],
        "kind": kind,
        "source": source,
        "model": spec["imageModel"] if source == "codex-cli" else None,
        "action": spec["action"],
        "mode": mode,
        "parent": job["parent"],
        "cols": cols,
        "rows": rows,
        "count": count,
        "fps": spec["fps"],
        "prompt": media.brief(spec),
        "review": "needs-visual-review",
    }
    forge.write(deliver / "asset.json", write_manifest)
    return result, source, str(deliver.relative_to(root))


def archive(conn, root, uid, group, stream):
    query = "batch" if group else "id"
    records = conn.execute(f"SELECT * FROM jobs WHERE {query}=? ORDER BY rowid", (uid,)).fetchall()
    if not records or any(r["status"] != "done" or not r["product"] for r in records):
        raise ValueError("请在资源全部完成后下载")
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        index = []
        for i, r in enumerate(records):
            base = root / r["product"]
            prefix = f"{i + 1:02d}-{r['kind']}/" if group else ""
            for path in base.rglob("*"):
                if path.is_file() and not path.is_symlink():
                    z.write(path, prefix + path.relative_to(base).as_posix())
            index.append(
                {"id": r["id"], "name": r["name"], "asset": prefix + "asset.json", "parent": r["parent"]}
            )
        if group:
            z.writestr("collection.json", json.dumps(index, ensure_ascii=False, indent=2))
