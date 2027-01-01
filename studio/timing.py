"""Frame times belong to source cells. Only playback formats expand a return trip."""

import io
import tempfile
from itertools import pairwise
from pathlib import Path

import forge
from PIL import Image


def normalize(value, count, fps):
    if value is None:
        value = {}
    if not isinstance(value, dict) or value.get("policy", "cycle") not in ("cycle", "oneshot", "pingpong"):
        raise ValueError("无效播放方式")
    ms = value.get("durationsMs")
    if ms is None:
        edges = [round(i * 1000 / fps) for i in range(count + 1)]
        ms = [b - a for a, b in pairwise(edges)]
    if (
        not isinstance(ms, list)
        or len(ms) != count
        or any(type(t) is not int or not 10 <= t <= 10000 for t in ms)
    ):
        raise ValueError("请为每帧设置 10 至 10000 的整数毫秒时长")
    return {"policy": value.get("policy", "cycle"), "durationsMs": ms}


def sequence(track):
    order = list(range(len(track["durationsMs"])))
    if track["policy"] == "pingpong":
        order += order[-2:0:-1]
    return order


def generated(folder, count, fps):
    for name in ("motion/motion.json", "walk/motion.json", "engine/animation.json"):
        path = folder / name
        if path.is_file():
            doc = forge.load(path)
            # Video packages already contain both directions in sourceIndices.
            policy = "oneshot" if doc.get("loopPolicy") == "oneshot" else "cycle"
            return normalize({"policy": policy, "durationsMs": doc.get("durationsMs")}, count, fps)
    return normalize(None, count, fps)


def gif(frames, track, settings):
    import preview_gif
    from workflows import record

    record(forge.VIDEO, "preview_gif.py", "save_preview_gif")

    order = sequence(track)
    scale = settings.get("gifScale", 1)
    plays = settings.get("gifPlays", 1 if track["policy"] == "oneshot" else 0)
    if type(scale) is not int or not 1 <= scale <= 8 or type(plays) is not int or not 0 <= plays <= 100:
        raise ValueError("GIF 倍率为 1 至 8，播放次数为 0 至 100")
    if frames[0].width * frames[0].height * len(order) * scale**2 > 33554432:
        raise ValueError("GIF 过大，请降低倍率或减少帧数")
    bg = settings.get("gifBackground")
    if bg and not isinstance(bg, str):
        raise ValueError("请使用十六进制背景色")
    stream = io.BytesIO()
    preview_gif.save_preview_gif(
        preview_gif.scale_nearest([frames[i] for i in order], scale),
        stream,
        [track["durationsMs"][i] for i in order],
        loop=plays,
        background=preview_gif.parse_hex(bg) if bg else None,
    )
    return stream.getvalue()


def measure(frames, track):
    """Measure a private copy. Convert fractional alpha only in the diagnostic."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = root / "clean"
        clean.mkdir()
        for i, frame in enumerate(frames):
            image = frame.copy()
            image.putalpha(frame.getchannel("A").point(lambda a: 255 if a >= 128 else 0))
            if not image.getbbox():
                raise ValueError(f"第 {i + 1} 帧没有可测量的主体，请排除空帧")
            if max(image.size) > 768:
                image.thumbnail((768, 768), Image.Resampling.NEAREST)
            image.save(clean / f"{i:03}.png")
        forge.write(
            root / "motion.json",
            {
                "anchor": [image.width // 2, image.height],
                "ticks": [max(1, round(ms * 0.06)) for ms in track["durationsMs"]],
            },
        )
        out = root / "report"
        forge.run("generate2dsprite", "living_idle", "measure", "--set", root, "--output-dir", out)
        return forge.load(out / "alive.json"), (out / "moves.png").read_bytes()
