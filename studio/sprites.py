"""Bridge Studio requests to Forge masters, action plans and engine clip exports."""

import sys

import forge
import numpy as np
from PIL import Image, ImageOps
from workflows import SPRITE, VIDEO, record

# Import the repository's pure functions. All other tools are isolated subprocesses.
sys.path.insert(0, str(forge.ROOT / "shared"))
sys.path.append(str(forge.SKILLS / SPRITE / "scripts"))
sys.path.append(str(forge.SKILLS / VIDEO / "scripts"))
import forge_core
import forge_matte
import fx_pixelfx
import generate2dsprite as sprite
import sprite_set

FACING = {
    "正面全身": "front",
    "正面": "front",
    "背面全身": "back",
    "背面": "back",
    "侧面全身": "right",
    "侧面": "right",
    "四分之三视角": "right",
    "跟随参考图": "front",
}


def key_for(reference):
    if not reference.is_file():
        return "#FF00FF"
    with Image.open(reference) as im:
        return forge_matte.choose_key_color(im.convert("RGBA"))["hex"]


def master_prompt(spec, folder):
    ref = folder / "reference.png"
    prop = spec["kind"] == "item"
    args = [
        "--name",
        "prop" if prop else "hero",
        "--class",
        "prop" if prop else "hero",
        "--subject",
        "a single game inventory item" if prop else "a full-body original game character",
        "--identity=" + (spec["prompt"] or "Match the subject in the attached reference."),
        "--finish",
        "pixel" if spec["style"] == "像素风" else "hd",
        "--genre=" + spec["style"],
        "--facing",
        "none" if prop else FACING.get(spec["view"], "front"),
        "--key",
        key_for(ref),
        "--extra=Art direction: " + spec["style"] + " " + spec["view"],
    ]
    if ref.exists():
        args.extend(["--identity-ref", ref])
    brief = folder / "brief"
    forge.run(SPRITE, "master_still", "prompt", *args, "--output-dir", brief)
    text = (brief / "prompt.txt").read_text(encoding="utf8")
    if spec["style"] in ("3D 卡通", "低多边形", "写实奇幻", "跟随参考图", "手绘水彩", "日系动漫"):
        text = "\n".join(
            "Style: " + spec["style"] + "。 Preserve clear contours. No text, logo, frame or watermark."
            if line.startswith("Style:")
            else line
            for line in text.splitlines()
        )
    return text


def standardize(spec, folder, source):
    # 'approve' is Forge's normalization verb. Studio review is an independent, explicit decision.
    master = folder / "deliver/master"
    forge.run(
        SPRITE,
        "master_still",
        "approve",
        "--spec",
        folder / "brief/spec.json",
        "--still",
        source,
        "--route",
        "codex-cli" if spec["imageModel"] == forge.IMAGE_MODEL else spec["imageModel"].split("/", 1)[0],
        "--prompt-file",
        folder / "prompt.txt",
        "--output-dir",
        master,
    )
    with Image.open(master / "master_rgba.png") as rgba:
        dims = tuple(map(int, spec["size"].split("x")))
        return ImageOps.pad(rgba.convert("RGBA"), dims, method=Image.Resampling.LANCZOS)


def action_plan(spec, folder, action):
    master = folder / "master"
    ref = folder / "reference.png"
    if not master.is_dir():
        # Native-alpha and solid-backdrop uploads can become a master without another image request.
        with Image.open(ref) as img:
            rgba = img.convert("RGBA")
        if rgba.getextrema()[3][0] == 255:
            rgb = np.asarray(rgba)[:, :, :3]
            edge = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1])).astype(np.int16)
            key = np.median(edge, axis=0).astype(np.int16)
            if np.mean(np.max(np.abs(edge - key), axis=1) < 40) < 0.68:
                raise ValueError("参考图含复杂背景，请先通过角色生成提取全身原画，或上传透明角色。")
            rgba = border_cut(rgba, 40, True)
        source = folder / "subject.png"
        rgba.save(source)
        forge.run(
            SPRITE,
            "master_still",
            "approve",
            "--still",
            source,
            "--route",
            "existing",
            "--name",
            "actor",
            "--subject",
            "the supplied character",
            "--identity",
            "Match the attached character exactly",
            "--facing",
            FACING.get(spec["view"], "front"),
            "--key",
            key_for(source),
            "--output-dir",
            master,
        )
    meta = forge.load(master / "master.json")
    facing = meta["facing"] if spec["view"] == "跟随参考图" else FACING.get(spec["view"], meta["facing"])
    view = facing if facing in ("front", "back") else "side"
    target = folder / "plan"
    forge.run(
        VIDEO,
        "sprite_set",
        "plan",
        "--master",
        master / "master.json",
        "--actions",
        action,
        "--views",
        view,
        "--max-takes",
        1,
        "--fps",
        spec["fps"],
        "--output-dir",
        target,
    )
    plan = forge.load(target / "set_plan.json")
    step = plan["actions"][0]
    if step["action"] != action:
        raise ValueError("动作计划与所选动作不匹配")
    words = sprite_set.prompt_words(facing, plan["key"], plan["style"], plan["pronoun"], action)
    for field in ("motion", "negatives"):
        step[field] = sprite_set.fill(step.get(field) or "", words)
    record(VIDEO, "sprite_set.py", "fill")
    # Publish only the derived plan. An uploaded character file stays in the private job directory.
    forge.write(
        folder / "deliver/action.json",
        {
            "library": plan["library"],
            "source": meta["files"]["master"]["sha256"],
            "identity": meta["identity_recap"],
            "action": step,
            "key": meta["key"],
            "view": view,
        },
    )
    return step, meta, words


def border_cut(im, tolerance, cutout):
    # Forge's chroma flood uses a magenta key. Apply the same edge-connectivity
    # rule to an arbitrary corner colour or white, retaining enclosed details.
    pixels = np.array(im)
    rgb = pixels[:, :, :3]
    color = np.median(rgb[[0, -1, 0, -1], [0, 0, -1, -1]], axis=0).astype(np.int16) if cutout else 255
    mask = np.max(np.abs(rgb.astype(np.int16) - color), axis=2) <= tolerance
    pixels[forge_matte._border_connected(mask | (pixels[:, :, 3] == 0), 4)] = 0
    result, _ = forge_core.alpha_hygiene(pixels)
    if not result.getbbox():
        raise ValueError("未检测到前景，请降低容差")
    return result


def pose_guide(out, step, words):
    cycle = step["action"] if step["view"] == "side" and step["action"] in ("walk", "run") else "none"
    target = out / "guide"
    forge.run(
        SPRITE,
        "plan_guide",
        "--frames",
        6,
        "--rows",
        2,
        "--cols",
        3,
        "--cycle",
        cycle,
        "--aspect",
        "3:2",
        "--output-dir",
        target,
    )
    prompt = (target / "prompt.txt").read_text(encoding="utf8")
    layout = prompt.split("Attach guide.png", 1)[1].split("Background:", 1)[0]
    if step["view"] != "side":
        layout = layout.replace("faces RIGHT", "faces " + words["facing"])
    return target / "guide.png", "Use the last image" + layout, cycle


def process_sheet(im, out, effect):
    raw = out / "source-sheet.png"
    im.save(raw)
    forge.run(
        SPRITE,
        "sheet_qc",
        "spill",
        "--input",
        raw,
        "--key",
        "none",
        "--rows",
        2,
        "--cols",
        3,
        "--output-dir",
        out / "spill",
    )
    mode = "fx" if effect else "sheet"
    dest = out / "processed"
    forge.run(
        SPRITE,
        "generate2dsprite",
        "process",
        "--input",
        raw,
        "--target",
        "asset",
        "--mode",
        mode,
        "--rows",
        2,
        "--cols",
        3,
        "--cell-size",
        512,
        "--scale-strategy",
        "registered",
        "--anchor-px",
        "256,256",
        "--align",
        "center",
        "--background-mode",
        "native_alpha",
        "--output-dir",
        dest,
    )
    with Image.open(dest / "sheet-transparent.png") as sheet:
        return sheet.convert("RGBA")


def grids(im, cols, rows, count):
    w, h = im.width // cols, im.height // rows
    boxes = forge_core.rounded_grid_boxes(w * cols, h * rows, rows, cols)[:count]
    doc = {"frames": [{"frame": {"x": x, "y": y, "w": r - x, "h": b - y}} for x, y, r, b in boxes]}
    record(SPRITE, "fx_pixelfx.py", "slice_sheet")
    return [Image.fromarray(a) for a in fx_pixelfx.slice_sheet(np.asarray(im), doc)]


def pack(frames, cols, w, h):
    arrays = []
    for im in frames:
        if im.size != (w, h):
            canvas = Image.new("RGBA", (w, h))
            canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
            im = canvas
        arrays.append(np.asarray(im))
    record(SPRITE, "fx_pixelfx.py", "pack_sheet")
    return Image.fromarray(fx_pixelfx.pack_sheet(arrays, cols))


def gif(frames, stream, fps):
    record(SPRITE, "generate2dsprite.py", "save_transparent_gif")
    sprite.save_transparent_gif(frames, stream, round(1000 / fps))


def engine_clips(frames, out, name, durations, anchor, loop=False, art="existing"):
    """Compile source-aligned RGBA into Aseprite and Godot. Keep empty cells in plain ZIP only."""
    raw = out / "input"
    raw.mkdir(parents=True)
    refs = []
    for i, im in enumerate(frames):
        _lo, hi = im.getextrema()[3]
        if not hi:
            raise ValueError("引擎导出要求每帧含可见像素，请排除空帧")
        # The native builder requires alpha. Retain every pixel and offset the shared root.
        path = raw / f"{i:04}.png"
        ImageOps.expand(im, border=1, fill=(0, 0, 0, 0)).save(path)
        refs.append("input/" + path.name)
    manifest = forge.write(
        out / "clips.json",
        {
            "schema": "generate2dsprite.animation_clips.v2",
            "frames": refs,
            "anchor_px": [v + 1 for v in anchor],
            "art_source": art,
            "placeholder": False,
            "clips": {
                name: {
                    "frames": list(range(len(frames))),
                    "duration_ms": durations,
                    "loop": loop,
                    "loop_policy": "cycle" if loop else "oneshot",
                }
            },
        },
    )
    forge.run(
        SPRITE,
        "build_animation_clips",
        "--manifest",
        manifest,
        "--output-dir",
        out / "compiled",
        "--no-reviews",
        "--tick-hz",
        1000,
    )
    export(out / "compiled/animation-clips.json", out / "formats", name)


def export(manifest, dest, name):
    forge.run(
        SPRITE, "export_engine", "--clips", manifest, "--target", "all", "--output-dir", dest, "--name", name
    )
