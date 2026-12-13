"""Sprite actions, keyed video and deterministic effects share an export contract."""

import hashlib
import math
import subprocess

import media
import numpy as np
from forge import VIDEO, load, run, write
from PIL import Image, ImageColor
from scipy import ndimage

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


def fx(spec, out):
    kind = FX.index(spec["view"])
    color = ImageColor.getrgb(spec["color"])

    def mix(target, amount):
        return "#{:02x}{:02x}{:02x}".format(*tuple(round(c * (1 - amount) + target * amount) for c in color))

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
    recipe = {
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
    path = write(out / "effect.json", recipe)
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


def video(spec, folder):
    # Decode a bounded local stream first. No audio, playlists or remote inputs.
    fps = spec["fps"]
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,matroska,webm,gif",
                "-i",
                str(folder / "input"),
                "-an",
                "-vf",
                f"fps={fps},scale=512:512:force_original_aspect_ratio=decrease",
                "-frames:v",
                "64",
                "-c:v",
                "ffv1",
                "-pix_fmt",
                "bgra",
                str(folder / "decoded.mkv"),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    except subprocess.SubprocessError as e:
        raise ValueError("请上传可解码的 MP4、MOV、WebM 或 GIF") from e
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
    return [media.read(p.read_bytes()) for p in sorted((target / "frames-clean").glob("clean_*.png"))]


def prepare_frames(frames, stabilize):
    if len(frames) < 2:
        raise ValueError("动作至少需要两帧")
    bounds = []
    clean = []
    for n, im in enumerate(frames):
        rgba = np.array(im)
        mask = rgba[:, :, 3] > 32
        labels, _ = ndimage.label(mask)
        counts = np.bincount(labels.ravel())
        counts[0] = 0
        keep = (counts >= max(3, mask.sum() * 0.001))[labels]
        box = Image.fromarray(keep).getbbox()
        if not box:
            raise ValueError(f"第 {n + 1} 帧缺少主体，请检查动作分格或抠图方式")
        if stabilize:
            rgba[~ndimage.binary_dilation(keep, iterations=2)] = 0
        bounds.append(box)
        clean.append(Image.fromarray(rgba))
    if len({hashlib.sha256(f.tobytes()).digest() for f in clean}) < 2:
        raise ValueError("画面没有变化，无法生成动画")
    # Remove horizontal drift and floor jitter only in stationary grounded cycles.
    if stabilize:
        roots = [((a + c) // 2, d) for a, b, c, d in bounds]
        left = max(r[0] for r in roots)
        floor = max(r[1] for r in roots)
        w, h = clean[0].size
        size = (w + left - min(r[0] for r in roots), h + floor - min(r[1] for r in roots))
        for i, (x, y) in enumerate(roots):
            canvas = Image.new("RGBA", size)
            canvas.paste(clean[i], (left - x, floor - y))
            clean[i] = canvas
    return clean


def package(frames, spec, out):
    effect = spec["kind"] == "effect"
    local = spec["mode"] == "video"
    code = spec["mode"] == "fx"
    action = "fx" if effect else ACTIONS[spec["action"]]
    loop = action in ("idle", "walk", "run")
    fps = spec["fps"]
    frames = prepare_frames(frames, loop and not local)
    src = out / "frames"
    src.mkdir()
    for i, f in enumerate(frames):
        f.save(src / f"clean_{i:04}.png")
    policy = "cycle" if loop else "oneshot"
    geometry = []
    if not effect:
        box = frames[0].getbbox()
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
    timing = out / "timing"
    if local and spec.get("findCycle") and loop:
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
        "none" if code or local else "auto",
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
    return media.pack(sequence, math.ceil(math.sqrt(len(sequence))))
