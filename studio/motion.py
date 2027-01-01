"""Sprite actions, keyed video and deterministic effects share an export contract."""

import hashlib
import math
import sys

import forge
import media
import sprites
from forge import VIDEO, load, run, write
from PIL import Image, ImageColor
from workflows import SPRITE

ACTIONS = {"待机": "idle", "行走": "walk", "奔跑": "run", "跳跃": "jump", "施法": "cast", "受击": "hurt"}
PHASES = {
    "待机": "直立、缓慢吸气、抬肩、吸气顶点、缓慢呼气、回到站立前一拍",
    "行走": "左脚触地、重心落下、右脚经过、右脚触地、重心落下、左脚经过。左右臂反向摆动",
    "奔跑": "左脚着地、左腿蹬地、腾空、右脚着地、右腿蹬地、腾空。近侧和远侧腿明暗不同",
    "跳跃": "直立、屈膝蓄力、起跳、腾空最高点、落地缓冲、恢复。保持地面位置固定，腾空时脚底明显升高",
    "施法": "站立、收手蓄力、抬手、向前释放、后坐、站稳，不要额外特效",
    "受击": "直立、突然向后缩、失衡、弯腰、恢复平衡、站稳",
}
FX = ["爆炸特效", "消除特效", "奖励特效", "魔法特效"]


sys.path.append(str(forge.SKILLS / "codeart2d" / "scripts"))


def fx_recipe(spec):
    kind = FX.index(spec["view"])
    color = ImageColor.getrgb(spec["color"])

    def mix(target, amount):
        return "#{:02x}{:02x}{:02x}".format(
            *tuple(round(c * (1 - amount) + target * amount) for c in color)
        )

    palette = {"core": "#ffffff", "light": mix(255, 0.5), "main": spec["color"], "edge": mix(0, 0.42)}
    count = spec["intensity"]
    shapes = [
        {
            "type": "ring",
            "radius": [3, 31],
            "width": [5, 1],
            "lifeMs": 600,
            "squash": [1, 0.86, 0.5, 1][kind],
        },
        {
            "type": "flash",
            "radius": [10, 4, 7, 5][kind],
            "rays": [9, 4, 6, 8][kind],
            "rayLength": [31, 16, 26, 18][kind],
            "lifeMs": 250,
        },
        {
            "type": "sparks",
            "count": count,
            "spread": [360, 360, 100, 360][kind],
            "angle": -90,
            "speed": 52,
            "lifeMs": 600,
            "length": 6,
            "gravity": 55 if kind == 2 else 0,
        },
    ]
    if kind == 1:
        shapes.append({"type": "ring", "radius": [16, 36], "width": [2, 1], "lifeMs": 350})
    if kind == 3:
        shapes.append(
            {
                "type": "slash",
                "center": [48, 48],
                "radius": 24,
                "width": 6,
                "from": -160,
                "to": 165,
                "endMs": 300,
            }
        )
    for shape in shapes:
        shape["colors"] = list(palette)
        if shape["type"] != "slash":
            shape["atMs"] = 0
    return {
        "schema": "codeart2d.fx.v1",
        "canvas": [96, 96],
        "origin": [48, 48],
        "palette": palette,
        "effects": [
            {
                "id": "burst",
                "durationMs": 600,
                "frameMs": 50,
                "impactMs": 300 if kind == 3 else 0,
                "seed": int(hashlib.sha256(spec["prompt"].encode()).hexdigest()[:7], 16),
                "primitives": shapes,
            }
        ],
    }


def preview_fx(spec):
    """Use the same primitives and rasterizer as the full Forge runtime export."""
    import fx_build

    fxspec = fx_build.FxSpec(fx_recipe(spec), base=forge.ROOT)
    renderer = fx_build.FxRenderer(fxspec, route="pixel", zoom=1, ss=8, coverage=0.5, backend="auto")
    try:
        baked = fx_build.bake_effect(fxspec.effects[0], renderer)
    except fx_build.CodeArtError as exc:
        raise ValueError("粒子预览失败，请调整粒子参数") from exc
    return [Image.fromarray(data) for data in baked["images"]]


def fx(spec, out):
    path = write(out / "effect.json", fx_recipe(spec))
    target = out / "fx"
    run(
        "codeart2d",
        "fx_build",
        "--spec",
        path,
        "--output-dir",
        target,
        "--build-clips",
        "--export-runtime",
        "--strict-qc",
    )
    clip = load(target / "clips.json")["clips"]["burst"]
    return [media.read((target / "frames" / f"{n}.png").read_bytes()) for n in clip["frames"]]


def video(spec, folder, crop=None):
    fps = spec["fps"]
    media.decode_video(folder, fps, 512, crop=crop)

    target = folder / "processed"
    run(
        VIDEO,
        "video2dsprite",
        "process",
        "--video",
        folder / "decoded.mkv",
        "--fps",
        fps,
        "--output-dir",
        target,
        "--registration",
        "fixed",
        "--frame-counts",
        6,
        "--key-mode",
        spec["keyMode"],
    )
    cleaned = target / "frames-clean"
    first = media.read((cleaned / "clean_0000.png").read_bytes())
    if spec["keyMode"] == "none" or first.getextrema()[3][0] > 0:
        return [media.read(p.read_bytes()) for p in sorted(cleaned.glob("clean_*.png"))]
    # A supplied clip has no pre-generation geometry. Reconstruct it from the
    # first keyed pose, preserving its scale and all subsequent airborne motion.
    action = ACTIONS[spec["action"]]
    anchor = sprites.forge_core.anchor_from_mask(sprites.forge_core.subject_mask(first), "stance")
    point = ",".join(map(str, anchor))
    guide = folder / "registration"
    target = folder / "deliver/registered"
    run(
        VIDEO,
        "prepare_i2v_input",
        "prepare",
        "--master",
        cleaned / "clean_0000.png",
        "--action",
        "ambient" if action == "jump" else action,
        "--scale",
        1,
        "--anchor",
        point,
        "--canvas",
        f"{first.width},{first.height}",
        "--root",
        point,
        "--margin",
        0,
        "--output-dir",
        guide,
    )
    run(
        VIDEO,
        "register_clip",
        "apply",
        "--job",
        guide / "registration_job.json",
        "--frames",
        cleaned,
        "--clip",
        action,
        "--output-dir",
        target,
    )
    return [media.read(p.read_bytes()) for p in sorted((target / "frames").glob("frame_*.png"))]


def prepare_frames(frames):
    if len(frames) < 2:
        raise ValueError("动作至少需要两帧")
    clean = []
    for n, im in enumerate(frames):
        im, _ = sprites.forge_core.alpha_hygiene(im)
        if not im.getbbox():
            raise ValueError(f"第 {n + 1} 帧缺少主体，请检查分格或抠图方式")
        clean.append(im)
    if len({hashlib.sha256(f.tobytes()).digest() for f in clean}) < 2:
        raise ValueError("画面没有变化，无法生成动画")
    return clean


def package(frames, spec, out):
    effect = spec["kind"] == "effect"
    local = spec["mode"] in ("video", "i2v")
    code = spec["mode"] == "fx"
    action = "fx" if effect else ACTIONS[spec["action"]]
    loop = action in ("idle", "walk", "run")
    fps = spec["fps"]
    frames = prepare_frames(frames)
    src = out / "frames"
    src.mkdir()
    for i, f in enumerate(frames):
        f.save(src / f"clean_{i:04}.png")
    policy = "cycle" if loop else "oneshot"
    geometry = []
    plate = local and spec.get("keyMode") == "none"
    if plate:
        # A retained background is a complete plate. The sprite finisher requires transparency.
        width, height = frames[0].size
        geometry = ["--source-size", f"{width},{height}", "--source-anchor", f"{width / 2},{height}"]
    elif not effect:
        lock = []
        if local and (out / "registered").exists():
            lock = ["--colour-lock", src / "clean_0000.png"]
        if not local:
            plan = load(out / "action.json")["action"] if (out / "action.json").exists() else {}
            align = out / "alignment"
            run(
                SPRITE,
                "scale_frames",
                "--frames",
                *sorted(src.glob("*.png")),
                "--scale-from",
                "1",
                "--resampler",
                "nearest",
                "--root-lock",
                "torso-x" if loop else "none",
                "--output-dir",
                align,
            )
            src = align / "frames"
            if (out.parent / "master/master_rgba.png").exists():
                lock = ["--colour-lock", out.parent / "master/master_rgba.png"]
            if plan and plan["kind"] == "oneshot":
                policy = "oneshot"
        with Image.open(min(src.glob("*.png"))) as first:
            box = first.getbbox()
        target = max(1, min(192, int((box[3] - box[1]) * 0.80)))
        fin = out / "finish"
        run(
            VIDEO,
            "finish_frames",
            "hd",
            "--frames",
            src,
            "--loop-policy",
            policy,
            *lock,
            "--target-height",
            target,
            "--output-dir",
            fin,
        )
        src = fin / "frames"
        report = load(fin / "finish.json")
        geometry = [
            "--source-size",
            ",".join(map(str, report["size"])),
            "--source-anchor",
            ",".join(map(str, report["anchor"])),
        ]
    if not code and not plate:
        run(
            SPRITE,
            "sheet_qc",
            "frames",
            "--frames",
            *sorted(src.glob("clean_*.png")),
            "--cycle",
            action if action in ("run", "walk") else "none",
            "--key",
            "none",
            "--output-dir",
            out / "checks",
        )
    timing = out / "timing"
    if spec.get("playback", "auto") != "auto":
        policy = spec["playback"]
        loop = policy != "oneshot"
    if local and spec.get("findCycle") and loop and policy == "cycle":
        opts = ["--kind", "idle"] if action == "idle" else ["--kind", "gait", "--state", action]
        run(
            VIDEO,
            "gait_loop",
            "select",
            "--frames-dir",
            src,
            "--fps",
            fps,
            "--policy",
            "cycle",
            *opts,
            "--output-dir",
            timing,
        )
    else:
        run(
            VIDEO,
            "retime",
            "--frames-dir",
            src,
            "--fps",
            fps,
            "--range",
            f"0:{len(frames)}",
            "--kind",
            "other" if action == "jump" else action,
            "--policy",
            policy,
            "--output-dir",
            timing,
        )
    folder = out / "engine"
    run(
        VIDEO,
        "engine_export",
        "package",
        "--clean-dir",
        src,
        "--selection",
        timing / "selection.json",
        "--name",
        action,
        "--formats",
        "png,webm",
        "--key",
        "none"
        if code or local
        else (load(out / "action.json")["key"] if (out / "action.json").exists() else "auto"),
        "--art-source",
        "code" if code else "existing" if local else "host_image",
        *geometry,
        "--output-dir",
        folder,
    )
    run(VIDEO, "engine_export", "verify", "--package", folder)
    run(VIDEO, "validate_animation", folder, "--require-verify", "--report", out / "validation.json")
    meta = load(folder / "animation.json")
    ready = sorted(src.glob("clean_*.png"))
    sequence = [media.read(ready[i].read_bytes()) for i in meta["sourceIndices"]]
    if code:
        sprites.export(out / "fx/compiled-clips/animation-clips.json", out / "formats", action)
    else:
        sprites.engine_clips(
            sequence,
            out / "sprite",
            action,
            meta["durationsMs"],
            meta["sourceAnchor"],
            loop,
            "existing" if local else "host_image",
        )
    return media.pack(sequence, math.ceil(math.sqrt(len(sequence))))
