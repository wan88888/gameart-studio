"""Image transforms for the local studio. All inputs are bytes, never client paths."""

import base64
import io
import json
import math
import subprocess
import tempfile
import zipfile
from itertools import pairwise
from pathlib import Path

import checkpoints
import cv2
import forge
import numpy as np
import providers
import sprites
import timing
from PIL import Image, ImageOps
from workflows import SPRITE, map_prompt, record

ROOT = Path(__file__).resolve().parent.parent


MAX_PIXELS = 16_777_216
KINDS = {
    "character": "角色",
    "animation": "动画",
    "item": "道具",
    "scene": "场景",
    "effect": "特效",
    "ui": "UI",
}
ACTIONS = ["待机", "行走", "奔跑", "跳跃", "施法", "受击"]
SIZES = ["1024x1024", "1536x1024", "1024x1536"]


def bounded(value, low, high):
    n = int(value)
    if not low <= n <= high:
        raise ValueError(f"请输入 {low} 到 {high} 之间的数值")
    return n


def check_size(w, h):
    if min(w, h) < 1 or max(w, h) > 16384 or w * h > MAX_PIXELS:
        raise ValueError("图片过大或网格无效，画布最多 1600 万像素")


def decode(url):
    if not isinstance(url, str) or not url.startswith("data:") or ";base64," not in url:
        raise ValueError("请先上传文件")
    return base64.b64decode(url.split(",", 1)[1], validate=True)


def read(data):
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP", "GIF"]) as im:
            check_size(*im.size)
            return ImageOps.exif_transpose(im).convert("RGBA")
    except (OSError, Image.DecompressionBombError) as e:
        raise ValueError("无法读取图片，请上传 PNG、JPG 或 WebP") from e


def png(im):
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def grid(spec, im):
    cols = bounded(spec.get("cols", 1), 1, 128)
    rows = bounded(spec.get("rows", 1), 1, 128)
    if cols > im.width or rows > im.height or cols * rows > 256:
        raise ValueError("网格超过图片尺寸或 256 帧上限")
    return cols, rows, bounded(spec.get("count", cols * rows), 1, cols * rows)


def slices(im, cols, rows, count):
    return sprites.grids(im, cols, rows, count)


def pack(frames, cols):
    w, h = max(f.width for f in frames), max(f.height for f in frames)
    cols = min(len(frames), cols)
    rows = math.ceil(len(frames) / cols)
    check_size(w * cols, h * rows)
    return sprites.pack(frames, cols, w, h), cols, rows, len(frames)


def detect_grid(im):
    """Find equal cells separated by transparent or flat-colour gutters."""
    data = np.asarray(im)
    mask = data[:, :, 3] > 40
    if mask.all():
        bg = np.median(data[[0, -1, 0, -1], [0, 0, -1, -1], :3], axis=0)
        mask = np.max(np.abs(data[:, :, :3].astype(np.int16) - bg.astype(np.int16)), axis=2) > 32

    def divisions(profile):
        n = len(profile)
        for cells in range(min(n // 8, 128), 1, -1):
            edges = np.rint(np.linspace(0, n, cells + 1)).astype(int)
            if all(profile[a:b].any() for a, b in pairwise(edges)) and all(
                not profile[i - 1 : i + 1].any() for i in edges[1:-1]
            ):
                return cells
        return 1

    cols, rows = divisions(mask.any(axis=0)), divisions(mask.any(axis=1))
    if cols * rows > 256:
        return 1, 1, 1
    return cols, rows, cols * rows


def process(im, spec):
    if spec.get("unpremultiply") is True:
        im = Image.fromarray(sprites.fx_pixelfx.straight_alpha(np.asarray(im.convert("RGBA"))))
    if spec.get("cutout") or spec.get("trim"):
        im = sprites.border_cut(im, bounded(spec.get("tolerance", 32), 0, 180), bool(spec.get("cutout")))
        if spec.get("trim"):
            x, y, w, h = cv2.boundingRect(np.asarray(im.getchannel("A")))
            im = im.crop((x, y, x + w, y + h))

    scale = bounded(spec.get("scale", 100), 10, 400) / 100
    size = tuple(max(1, round(v * scale)) for v in im.size)
    check_size(*size)
    if spec.get("pixel") and not (scale.is_integer() or (1 / scale).is_integer()):
        # The Forge nearest sampler accepts whole or reciprocal integer ratios only.
        return im.resize(size, Image.Resampling.NEAREST)
    return sprites.forge_core.resample_rgba(
        im, scale, "nearest" if spec.get("pixel") else "lanczos", out_size=size
    )


def decode_video(folder, fps, side, crop=None):
    """Restrict the untrusted upload before handing a bounded lossless stream to Forge."""
    filters = [f"fps={fps}"]
    if crop:
        # Only use numeric fractions from the Forge receipt, never raw filter expressions.
        x, y, w, h = (float(crop[k]) for k in ("x", "y", "width", "height"))
        if not (0 <= x < x + w <= 1.000001 and 0 <= y < y + h <= 1.000001):
            raise ValueError("视频裁切范围无效")
        filters.append(f"crop=iw*{w:.6f}:ih*{h:.6f}:iw*{x:.6f}:ih*{y:.6f}")
    filters.append(f"scale={side}:{side}:force_original_aspect_ratio=decrease")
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
                ",".join(filters),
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
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("请检查视频格式和本机 FFmpeg") from exc


def clip(raw, fps):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)
        (path / "input").write_bytes(raw)
        decode_video(path, fps, 384)
        forge.run(
            forge.VIDEO,
            "video2dsprite",
            "extract",
            "--video",
            path / "decoded.mkv",
            "--output-dir",
            path / "frames",
        )
        frames = [read(f.read_bytes()) for f in sorted((path / "frames").glob("frame_*.png"))]
        if not frames:
            raise ValueError("视频中没有可用画面")
        return pack(frames, min(8, math.ceil(math.sqrt(len(frames)))))


def tool(spec):
    op = spec["op"]
    if op == "merge":
        sources = spec["sources"]
        if not 1 <= len(sources) <= 128:
            raise ValueError("请选择 1 到 128 张图片")
        frames, pixels = [], 0
        for url in sources:
            im = read(decode(url))
            pixels += im.width * im.height
            if pixels > MAX_PIXELS:
                raise ValueError("图片总面积过大，请减少帧数")
            frames.append(im)
        return pack(frames, bounded(spec["cols"], 1, 128))
    raw = decode(spec["source"])
    if op == "clip":
        return clip(raw, bounded(spec["fps"], 1, 30))
    im = read(raw)
    if op == "detect":
        return im, *detect_grid(im)
    if op == "process":
        return process(im, spec), 1, 1, 1
    raise ValueError("不支持的工具")


def export(im, spec):
    cols, rows, count = grid(spec, im)
    fps = bounded(spec.get("fps", 10), 1, 30)
    frames = list(slices(im, cols, rows, count))
    stream = io.BytesIO()
    track = timing.normalize(spec.get("timing"), count, fps)
    order = timing.sequence(track)
    if spec["op"] == "gif":
        return timing.gif(frames, track, spec), "image/gif"
    if spec["op"] == "engine":
        (ROOT / "outputs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "outputs") as tmp:
            output = Path(tmp) / "sprite"
            w, h = frames[0].size
            sprites.engine_clips(
                [frames[i] for i in order],
                output,
                "sprite",
                [track["durationsMs"][i] for i in order],
                [w // 2, h // 2],
                loop=count > 1 and track["policy"] != "oneshot",
            )
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
                for path in output.rglob("*"):
                    if path.is_file():
                        z.write(path, path.relative_to(output).as_posix())
        return stream.getvalue(), "application/zip"

    w, h = frames[0].size
    manifest = {
        "timing": track,
        "cols": cols,
        "rows": rows,
        "count": count,
        "fps": fps,
        "image": "sheet.png",
        "frames": {},
    }
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("sheet.png", png(im))
        for n, frame in enumerate(frames):
            name = f"frames/{n:03d}.png"
            archive.writestr(name, png(frame))
            manifest["frames"][name] = {"x": n % cols * w, "y": n // cols * h, "w": w, "h": h}
        archive.writestr("atlas.json", json.dumps(manifest, indent=2))
    return stream.getvalue(), "application/zip"


def brief(spec):
    if spec.get("mode") == "fx":
        return f"程序化特效 · {spec['view']} · {spec['color']} · {spec['intensity']} 粒子。{spec['prompt']}"
    if spec.get("mode") == "video":
        return f"本地视频 · {spec['action']} · {spec['fps']} FPS"
    if spec.get("mode") == "map":
        return f"已有底图 · {spec['view']} · {spec['size']}"
    kind, size = spec["kind"], spec["size"]
    subject = spec["prompt"] or "忠实保留参考图的角色特征与配色"
    desc = (
        f"原创游戏{KINDS[kind]}素材。{subject}。风格：{spec['style']}。构图：{spec['view']}。画布 {size}。"
    )
    if kind == "scene":
        if spec.get("cells"):
            desc += "最后一张参考图为布局约束图，严格按原位置和比例绘制。绿色为平地，黄褐色为可通行道路，蓝色为水域，灰色为不可通过的岩石或建筑。不要画说明、格线或图例。路线必须贯通。"
        if spec["view"] == "无缝地形":
            desc += "俯视平铺游戏地表纹理，边缘连续，不含地平线、边框或独立物体。"
        return desc + "完整满幅场景，无文字，无界面。"
    if kind == "animation":
        import motion

        desc += motion.PHASES[spec["action"]] + "。"
        desc += (
            f"同一个参考角色的{spec['action']}动作，6 个依次变化的关键姿势，"
            "严格等分为三列两行，按从左到右、从上到下排列，每格一个完整全身。"
            "镜头、角色大小和脚底基线一致，每格四周留白 12%，无分割线。"
        )
    elif kind == "effect" and spec.get("mode") == "sequence":
        desc += "绘制同一个特效从聚能、迸发、峰值、扩散、消散到残余星点的六个不同时间点。严格三列两行等分，逐行排列，中心不动，格子无边框，每格四周留白 15%，每帧有可见内容。"
    else:
        desc += "单个主体完整居中，四周留白，轮廓清晰。"
    return desc + "无文字、无投影、无水印。背景严格纯色 #FF00FF，主体避免洋红色。"


def generate(spec, folder):
    forge.check_models(spec.get("imageModel", forge.IMAGE_MODEL), spec.get("videoModel", forge.MOTION_MODE))
    import motion

    kind = spec["kind"]
    target = folder / "deliver"
    target.mkdir(exist_ok=True)
    references = [p for p in (folder / "reference.png", folder / "layout.png") if p.exists()]
    text = brief(spec)
    size = spec["size"]
    key = "magenta"
    if kind in ("character", "item"):
        text = sprites.master_prompt(spec, folder)
        size = "1024x1024"
    elif kind == "scene" and spec.get("cells"):
        text += "\n" + map_prompt(spec, (folder / "reference.png").exists())
    elif kind == "animation":
        step, meta, words = sprites.action_plan(spec, folder, motion.ACTIONS[spec["action"]])
        guide, layout, cycle = sprites.pose_guide(target, step, words)
        references = [folder / "master/master.png", guide]
        if cycle != "none":
            text = text.replace(motion.PHASES[spec["action"]] + "。", "")
        key = meta["key"]
        text = (
            f"Identity: {meta['identity_recap']}. {step['motion']} {step['negatives']}\n"
            + text.replace("#FF00FF", words["key"]).replace("主体避免洋红色", "主体避免使用背景色")
            + "\n"
            + layout
        )
    elif spec.get("mode") == "sequence":
        guide = target / "guide.png"
        forge.run(
            SPRITE,
            "make_layout_guide",
            "--rows",
            2,
            "--cols",
            3,
            "--cell-width",
            512,
            "--cell-height",
            512,
            "--output",
            guide,
        )
        references.append(guide)
        text += "最后一张图仅用于分格定位，禁止绘制引导线、边框和背景色带。"
    if (folder / "style.png").exists():
        pos = int((folder / "reference.png").exists() or kind == "animation")
        references.insert(pos, folder / "style.png")
        text += f"\n第 {pos + 1} 张图仅参考笔触、材质与色彩，不复制其主体和构图。"
    (folder / "prompt.txt").write_text(text, encoding="utf8")

    def generate_source():
        if providers.paid(spec):
            return providers.route(folder, spec["imageModel"], references, size=size)
        return forge.image(folder, size, references)

    source, receipt = checkpoints.obtain(
        folder, spec.get("imageModel", forge.IMAGE_MODEL), size, references, generate_source
    )
    with Image.open(source) as generated:
        check_size(*generated.size)
        forge.write(
            target / "generation.json", {**receipt, "requested": size, "actual": list(generated.size)}
        )
    if kind in ("character", "item"):
        return sprites.standardize(spec, folder, source), 1, 1, 1
    im = read(source.read_bytes())
    if kind == "scene":
        return im, 1, 1, 1
    im, info = sprites.forge_matte.key_still(im, key=key)
    record("shared", "forge_matte.py", "key_still")
    forge.write(target / "matte.json", info)
    if kind == "animation" or spec.get("mode") == "sequence":
        im = im.resize((1536, 1024), Image.Resampling.LANCZOS)
        return sprites.process_sheet(im, target, kind == "effect"), 3, 2, 6
    dims = tuple(map(int, spec["size"].split("x")))
    return ImageOps.pad(im, dims, method=Image.Resampling.LANCZOS), 1, 1, 1


def generate_video(spec, folder):
    """Plan an action on the normalized master. Only a silent video track enters the package."""
    import motion

    step, meta, words = sprites.action_plan(spec, folder, motion.ACTIONS[spec["action"]])
    prompt = (
        f"Animate this single full-body character. {meta['identity_recap']}. "
        f"Facing {words['facing']}. {step['motion']} {step['negatives']} "
        f"Keep identity, framing, palette and scale fixed. Static flat {words['key']} background. "
        f"No text, camera movement, cuts, music or audio. {spec['style']} {spec['view']} {spec['prompt']}"
    )
    (folder / "prompt.txt").write_text(prompt, encoding="utf8")
    refs = [folder / "master/master.png"]
    path, receipt = checkpoints.obtain(
        folder,
        spec["videoModel"],
        spec.get("omni", spec["seconds"]),
        refs,
        lambda: providers.route(
            folder, spec["videoModel"], refs, seconds=spec["seconds"], omni=spec.get("omni")
        ),
        video=True,
    )
    target = folder / "deliver"
    forge.write(target / "generation.json", receipt)
    clip = target / "source.mp4"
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
                "mov",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-an",
                "-map_metadata",
                "-1",
                "-c:v",
                "copy",
                "-movflags",
                "+faststart",
                str(clip),
            ],
            check=True,
            timeout=60,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("已收到视频，封装失败。请先检查本地任务和账单") from e
    (folder / "input").hardlink_to(clip)
    return receipt.get("crop")
