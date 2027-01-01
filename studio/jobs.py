"""Validated work orders, artifact packages and the serial generator."""

import hashlib
import json
import re
import shutil
import time
import uuid
import zipfile

import assembly
import atelier
import checkpoints
import forge
import media
import production
import providers
import storage
import timing
import workflows
import world
from database import assets, jobs, projects
from database import preferences as settings
from sqlalchemy import select

import motion

LOCAL = {"map", "video", "fx"}
MODES = {"scene": ("ai", "map"), "animation": ("ai", "video", "i2v"), "effect": ("sequence", "fx", "ai")}
PREFERENCES = {
    "imageModel": forge.IMAGE_MODEL,
    "videoModel": forge.MOTION_MODE,
    "effects": "sequence",
    "fps": 10,
}


def preferences(conn, update=None):
    if update is not None:
        forge.check_models(update["imageModel"], update["videoModel"])
        if update["videoModel"] == forge.OMNI:
            raise ValueError("Gemini Omni 仅限本次选择，不能设为默认视频模型")
        allowed = providers.catalog(conn, "admin")
        for model in (update["imageModel"], update["videoModel"]):
            if (
                model not in (forge.IMAGE_MODEL, forge.MOTION_MODE)
                and not allowed[model.split("/", 1)[0]]["enabled"]
            ):
                raise ValueError("该供应商未配置或请求次数已用尽")
        if update["effects"] not in MODES["effect"]:
            raise ValueError("请选择支持的特效方式")
        cfg = {k: update[k] for k in PREFERENCES}
        cfg["fps"] = media.bounded(cfg["fps"], 4, 24)
        conn.execute(settings.delete().where(settings.c.id == 1))
        conn.execute(settings.insert().values(id=1, config=json.dumps(cfg)))
    row = conn.execute(select(settings.c.config).where(settings.c.id == 1)).first()
    return json.loads(row[0]) if row else PREFERENCES.copy()


def normalize(item, config):
    spec = {
        k: str(item.get(k, "")).strip()[:1200]
        for k in ("kind", "name", "view", "style", "prompt", "action", "size")
    }
    kind = spec["kind"]
    if kind not in media.KINDS or spec["size"] not in media.SIZES:
        raise ValueError("生成类型或尺寸无效")
    mode = item.get("mode", config["effects"] if kind == "effect" else "ai")
    if mode == "atelier":
        return atelier.normalize(spec, item)
    forge.check_models(item.get("imageModel", forge.IMAGE_MODEL), item.get("videoModel", forge.MOTION_MODE))
    # An obsolete default for an unused route must not block a local or unrelated job.
    video = (
        item.get("videoModel", config["videoModel"])
        if kind == "animation" and mode != "video"
        else forge.MOTION_MODE
    )
    if video == forge.OMNI and item.get("videoModel") != video:
        raise ValueError("请为本次动画明确选择 Gemini Omni")
    if "omni" in item and video != forge.OMNI:
        raise ValueError("Omni 视频参数仅适用于 Gemini Omni")
    spec["videoModel"] = video
    spec["imageModel"] = (
        item.get("imageModel", config["imageModel"])
        if mode not in LOCAL and video == forge.MOTION_MODE
        else forge.IMAGE_MODEL
    )
    forge.check_models(spec["imageModel"], spec["videoModel"])
    if mode not in MODES.get(kind, ("ai",)):
        raise ValueError("生成方式与素材类型不匹配")
    if kind == "animation" and mode != "video":
        if spec["videoModel"] != forge.MOTION_MODE:
            mode = "i2v"
        elif mode == "i2v":
            raise ValueError("请先选择图生视频模型")
    spec["mode"] = mode
    spec["fps"] = 20 if mode == "fx" else media.bounded(item.get("fps", config["fps"]), 4, 24)
    if kind == "animation":
        if spec["action"] not in motion.ACTIONS:
            raise ValueError("请选择有效动作")
        if mode == "i2v":
            record = providers.choices()[video]
            durations = record["video"]["durations"]
            values = durations.get("values") or list(
                range(durations["min"], durations["max"] + 1, durations["step"])
            )
            spec["seconds"] = min(values, key=lambda n: abs(n - 4))
            if video == forge.OMNI:
                options = {"seconds": 4, "resolution": "720p", "pin": False, **item.get("omni", {})}
                if options["resolution"] not in record["video"]["resolutions"] or options["seconds"] not in values:
                    raise ValueError("请检查 Omni 视频时长和分辨率")
                if options["pin"] and options["seconds"] > record["last_frame_max_duration"]:
                    raise ValueError("固定尾帧时，Omni 视频最长 10 秒")
                spec["omni"] = options
                spec["seconds"] = options["seconds"]
            spec["fps"] = min(spec["fps"], 64 // spec["seconds"])
        spec["playback"] = item.get("playback", "auto")
        if spec["playback"] not in ("auto", "cycle", "oneshot", "pingpong"):
            raise ValueError("播放模式无效")
        if spec["playback"] == "pingpong" and spec["action"] != "待机":
            raise ValueError("自动生成往返仅适用于待机，其他动作请使用动画预览编辑")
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
            spec["split"] = item.get("split", 0)
            if spec["split"] not in (0, 2, 4):
                raise ValueError("分块数量无效")
            spec["cells"] = world.layout(spec["size"], item.get("cells", ""))[2]
        elif mode == "map" and spec["view"] != "无缝地形":
            raise ValueError("请先选择地图或地形")
    return spec


def enqueue(conn, data, root, logged_in, project="default", actor=None):
    items = data["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError("一次可提交 1 至 100 个任务")
    submission = ""
    if data.get("requestId"):
        key = json.dumps([(actor or {}).get("id"), data], sort_keys=True).encode()
        submission = hashlib.sha256(key).hexdigest()
        conn.execute(select(projects.c.id).where(projects.c.id == project).with_for_update())
        saved = conn.execute(
            select(jobs.c.id, jobs.c.batch)
            .where(jobs.c.project == project, jobs.c.submission == submission)
            .order_by(jobs.c.position)
        ).all()
        if saved:
            return {"ids": [r.id for r in saved], "batch": saved[0].batch}
    config = {**PREFERENCES, **preferences(conn)}
    specs = []
    for item in items:
        resolved, frozen = production.resolve(conn, project, item)
        spec = normalize(resolved, config)
        if frozen:
            spec["production"] = frozen
        specs.append(spec)
    if data.get("reference") and len(specs) > 12:
        raise ValueError("共用上传文件的批次最多 12 项，较大批次请使用角色档案")
    providers.authorize(conn, specs, data.get("paidModels", []), actor)
    if any(providers.active(s) == forge.IMAGE_MODEL for s in specs) and not logged_in():
        raise ValueError("请先在本机使用 ChatGPT 登录 Codex")
    reference = media.read(media.decode(data["reference"])) if data.get("reference") else None
    prior = ""
    if reference and data.get("referenceId"):
        found = (
            conn.execute(
                select(jobs.c.id, jobs.c.asset)
                .join(assets, jobs.c.asset == assets.c.id)
                .where(
                    jobs.c.project == project,
                    jobs.c.asset == data["referenceId"],
                    jobs.c.kind == "character",
                    jobs.c.status == "done",
                    assets.c.trashed == 0,
                )
            )
            .mappings()
            .first()
        )
        if (
            found
            and media.decode(data["reference"])
            == storage.cached(root, root / (found["asset"] + ".png")).read_bytes()
        ):
            prior = found["id"]
    video = media.decode(data["video"]) if data.get("video") else None
    batch = uuid.uuid4().hex if len(items) > 1 or data.get("batch") else ""
    specs.sort(key=lambda s: s["kind"] != "character")
    parents = {}
    ids = []
    created = int(time.time() * 1000)
    for position, spec in enumerate(specs):
        uid = uuid.uuid4().hex
        kind, mode = spec["kind"], spec["mode"]
        if mode == "video" and (len(items) != 1 or not video):
            raise ValueError("请单独上传一段动作视频")
        if mode == "atelier":
            atelier.validate_input(conn, project, spec, reference)
        if mode == "map" and not reference:
            raise ValueError("请上传地图底图")
        frozen = spec.get("production", {})
        identity = frozen.get("identity")
        link = frozen.get("link")
        if kind == "character":
            parents.setdefault(spec["name"], []).append(uid)
        linked = ""
        is_motion = kind == "animation" and mode in ("ai", "i2v")
        if is_motion:
            if link:
                if len(parents.get(link, [])) != 1:
                    raise ValueError("未找到唯一的同批角色：" + link)
                linked = parents[link][0]
            elif not identity:
                if len(parents) == 1 and len(next(iter(parents.values()))) == 1:
                    linked = next(iter(parents.values()))[0]
                elif parents:
                    raise ValueError("有多名角色，请为每个动作指定关联角色")
                else:
                    linked = prior
            elif identity:
                linked = (
                    conn.scalar(
                        select(jobs.c.id).where(
                            jobs.c.project == project,
                            jobs.c.asset == identity,
                            jobs.c.kind == "character",
                            jobs.c.status == "done",
                        )
                    )
                    or ""
                )
        if is_motion and not (reference or linked or identity):
            raise ValueError("请上传角色图或在同批次生成角色")
        providers.check_references(spec, bool(reference or identity))
        if (
            not spec["prompt"]
            and reference is None
            and mode not in LOCAL
            and mode != "atelier"
            and not linked
        ):
            raise ValueError("请输入描述或选择参考图")
        name = spec["name"][:48] or spec["prompt"][:16] or media.KINDS[kind]
        spec["hasReference"] = bool((reference or identity) and mode not in ("video", "fx") and not linked)
        spec["author"] = (actor or {}).get("name", "")
        origin = spec.get("recipe", {}).get("source") or linked
        if identity:
            spec["origin"] = identity
        if origin:
            spec["origin"] = (
                conn.scalar(select(jobs.c.asset).where(jobs.c.id == origin, jobs.c.project == project))
                or ""
            )
        elif data.get("referenceId"):
            spec["origin"] = (
                conn.scalar(
                    select(assets.c.id).where(
                        assets.c.id == data["referenceId"],
                        assets.c.project == project,
                        assets.c.trashed == 0,
                    )
                )
                or ""
            )
        ids.append(uid)
        conn.execute(
            jobs.insert().values(
                id=uid,
                name=name,
                kind=kind,
                spec=json.dumps(spec, ensure_ascii=False),
                status="queued",
                error="",
                created=created,
                batch=batch,
                parent=linked,
                position=position,
                submission=submission,
                project=project,
            )
        )
    for uid, spec in zip(ids, specs, strict=True):
        folder = root / uid
        folder.mkdir()
        if spec["hasReference"]:
            identity = spec.get("production", {}).get("identity")
            if identity:
                shutil.copyfile(storage.cached(root, root / (identity + ".png")), folder / "reference.png")
            else:
                reference.save(folder / "reference.png")
        if spec["mode"] == "video":
            (folder / "input").write_bytes(video)
        storage.publish(root, folder)
    return {"ids": ids, "batch": batch}


def retry(conn, uid, project="default", actor=None, confirmed=()):
    original = conn.scalar(select(jobs.c.spec).where(jobs.c.id == uid, jobs.c.project == project))
    if not original:
        raise ValueError("该任务无法重试")
    spec = json.loads(original)
    providers.authorize(conn, [spec], confirmed, actor)
    updated = conn.execute(
        jobs.update()
        .where(jobs.c.project == project, jobs.c.id == uid, jobs.c.status.in_(("failed", "cancelled")))
        .values(
            status="queued",
            error="",
            stage="",
            timeline="",
            cancel_requested=0,
            spec=json.dumps(spec, ensure_ascii=False),
        )
    )
    if not updated.rowcount:
        raise ValueError("该任务无法重试")
    # A paid dependent always needs its own fresh confirmation.
    blocked = conn.execute(
        select(jobs.c.id, jobs.c.spec).where(
            jobs.c.parent == uid,
            jobs.c.project == project,
            jobs.c.status == "failed",
            jobs.c.stage == "blocked",
        )
    ).all()
    resume = [child for child, saved in blocked if not providers.paid(json.loads(saved))]
    if resume:
        conn.execute(
            jobs.update()
            .where(jobs.c.id.in_(resume))
            .values(status="queued", error="", stage="", cancel_requested=0)
        )
    return {"ids": [uid]}


def produce(root, job, spec, stage, logged_in, master=None):
    folder = root / job["id"]
    ready = checkpoints.packed(root, folder, stage)
    if ready:
        return ready
    out = folder / uuid.uuid4().hex
    out.mkdir()
    if providers.active(spec) == forge.IMAGE_MODEL and not logged_in():
        raise ValueError("请使用 ChatGPT 登录本机 Codex")
    if (folder / "reference.png").exists():
        shutil.copyfile(folder / "reference.png", out / "reference.png")
    style_ref = spec.get("production", {}).get("style", {}).get("reference")
    if style_ref and spec["mode"] not in LOCAL and spec["mode"] != "i2v":
        shutil.copyfile(storage.cached(root, root / (style_ref + ".png")), out / "style.png")
    deliver = out / "deliver"
    deliver.mkdir()
    if master is not None:
        shutil.copytree(master, out / "master")
    with checkpoints.session(root, folder, stage), workflows.tracking(spec, deliver):
        built = _build(root, job, spec, stage, folder, out, deliver)
    checkpoints.remember(deliver)
    checkpoints.preview(root, folder, stage, built[0][0])
    return built


def _build(root, job, spec, stage, folder, out, deliver):
    mode, kind = spec["mode"], spec["kind"]
    if mode == "atelier":
        result = atelier.build(root, job["project"], spec, out, deliver, stage)
    elif mode == "fx":
        stage("烘焙粒子与运行时")
        frames = motion.fx(spec, deliver)
    elif mode == "i2v":
        stage("图生视频 · " + spec["videoModel"])
        crop = media.generate_video(spec, out)
        stage("视频抽帧与抠图")
        frames = motion.video(spec, out, crop=crop)
    elif mode == "video":
        stage("视频抽帧与抠图")
        (out / "input").hardlink_to(folder / "input")
        frames = motion.video(spec, out)
    elif mode == "map":
        stage("读取已有底图")
        im = media.read((out / "reference.png").read_bytes())
        result = im, 1, 1, 1
    else:
        stage("Codex 生成中" if not providers.paid(spec) else "付费生图 · " + spec["imageModel"])
        if spec.get("cells"):
            world.guide(spec, out)
        result = media.generate(spec, out)
        stage("整理生成结果")
        if kind == "animation" or mode == "sequence":
            frames = list(media.slices(*result))
    if mode != "atelier" and kind == "scene":
        stage("地形、碰撞与导航校验" if spec.get("cells") else "处理场景")
        result = world.build(result[0], spec, deliver)
    if mode != "atelier" and (kind == "animation" or mode in ("fx", "sequence")):
        stage("整理帧、校验与导出")
        result = motion.package(frames, spec, deliver)
    stage("保存资源包")
    image, cols, rows, count = result
    source = {"map": "existing", "fx": "code", "video": "video"}.get(mode, "codex-cli")
    if mode == "atelier" and not providers.active(spec):
        source = "forge"
    if providers.paid(spec):
        source = "api:" + providers.paid(spec).split("/", 1)[0]
    image.save(deliver / "asset.png")
    track = timing.generated(deliver, count, spec["fps"]) if count > 1 else None
    if count > 1:
        gif, _ = media.export(
            image,
            {"cols": cols, "rows": rows, "count": count, "fps": spec["fps"], "op": "gif", "timing": track},
        )
        (deliver / "preview.gif").write_bytes(gif)
    write_manifest = {
        "timing": track,
        "name": job["name"],
        "kind": kind,
        "source": source,
        "model": providers.active(spec),
        "action": spec["action"],
        "mode": mode,
        "parent": job["parent"],
        "cols": cols,
        "rows": rows,
        "count": count,
        "fps": spec["fps"],
        "prompt": (out / "prompt.txt").read_text(encoding="utf8")
        if (out / "prompt.txt").exists()
        else spec["prompt"] or job["name"]
        if mode == "atelier"
        else media.brief(spec),
        "review": "needs-visual-review",
    }
    if spec.get("production"):
        forge.write(deliver / "production.json", spec["production"])
    flow = spec.get("production", {}).get("flow")
    if flow:
        stage("执行工作流 · " + flow["name"])
        try:
            preview, data, mime = assembly.execute(flow, result, spec["fps"], track)
            preview.save(deliver / "workflow-preview.png")
            (deliver / ("workflow.gif" if mime == "image/gif" else "workflow.zip")).write_bytes(data)
        except ValueError as exc:
            forge.write(
                deliver / "flow-qa.json",
                {"checks": [{"id": "workflow_export", "status": "fail", "value": str(exc)}]},
            )
    forge.write(deliver / "asset.json", write_manifest)
    return result, source, str(deliver.relative_to(root))


def archive(conn, root, uid, group, stream, project="default"):
    query = jobs.c.batch if group else jobs.c.id
    records = (
        conn.execute(
            select(jobs)
            .where(query == uid, jobs.c.project == project)
            .order_by(jobs.c.created, jobs.c.position)
        )
        .mappings()
        .all()
    )
    if not records or any(r["status"] != "done" or not r["product"] for r in records):
        raise ValueError("请在资源全部完成后下载")
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        index = []
        for i, r in enumerate(records):
            base = storage.product(root, r["product"])
            prefix = f"{i + 1:02d}-{r['kind']}/" if group else ""
            if r["review"]:
                z.writestr(prefix + "studio-review.json", r["review"])
                z.writestr(
                    prefix + "review-history.json",
                    json.dumps(production.history(conn, project, r["asset"]), ensure_ascii=False),
                )
            for path in base.rglob("*"):
                if path.is_file() and not path.is_symlink():
                    z.write(path, prefix + path.relative_to(base).as_posix())
            index.append(
                {"id": r["id"], "name": r["name"], "asset": prefix + "asset.json", "parent": r["parent"]}
            )
        if group:
            z.writestr("collection.json", json.dumps(index, ensure_ascii=False, indent=2))
