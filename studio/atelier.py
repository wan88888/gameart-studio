"""Fixed Forge recipes for the Studio queue. No client paths, commands or provider fallback."""

import json
import shutil
from typing import Literal

import checkpoints
import forge
import idle as idle_motion
import media
import numpy as np
import sprites
import storage
import world
from database import assets, jobs
from PIL import Image, ImageColor, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from workflows import MAP, SPRITE, VIDEO, record

KINDS = {
    "directions": "animation",
    "turn": "item",
    "props": "item",
    "paint": "animation",
    "idle": "animation",
    "refine": "animation",
    "walk": "animation",
    "matte": "character",
    "edit": "item",
    "styles": "scene",
    "world": "scene",
    "side": "scene",
    "effects": "effect",
}


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Literal[
        "directions",
        "turn",
        "props",
        "paint",
        "idle",
        "refine",
        "walk",
        "matte",
        "edit",
        "styles",
        "world",
        "side",
        "effects",
    ]
    codex: bool = False
    idle: idle_motion.Settings = Field(default_factory=idle_motion.Settings)
    color: str = Field("#3387bb", pattern=r"^#[a-fA-F0-9]{6}$")
    form: Literal["chest", "bottle", "tower"] = "chest"
    angles: Literal[8, 16, 32] = 16
    mirror: bool = True
    rows: int = Field(2, ge=1, le=6)
    cols: int = Field(3, ge=1, le=6)
    labels: list[str] = Field(default_factory=list, max_length=36)
    key: Literal["auto", "magenta", "green", "blue"] = "auto"
    pixels: bool = True
    height: int = Field(64, ge=24, le=192)
    small: str = Field("", max_length=160)
    colors: int = Field(40, ge=8, le=96)
    view: Literal["above", "side", "stage"] = "above"
    styles: list[str] = Field(default_factory=list, max_length=6)
    source: str = Field("", pattern=r"^(?:[a-f0-9]{32})?$")
    tween: bool = False
    fix: str = Field("", max_length=300)
    frame: int = Field(1, ge=1, le=6)
    unpremultiply: bool = False
    ramp: str = Field("", max_length=150)
    loop: bool = True
    hand: tuple[float, float, float, float] | None = None
    grip: str = Field("", max_length=150)
    foreground: str = Field("", max_length=250)
    shines: str = Field("", max_length=250)
    poses: list[str] = Field(default_factory=list, max_length=6)
    dots: list[tuple[int, int, str]] = Field(default_factory=list, max_length=1024)
    terrain: str = Field("", pattern=r"^(?:[.wxse]{96})?$")
    split: Literal[0, 2, 4] = 0
    smooth: bool = False
    speed: float = Field(1, ge=0, le=3)
    waves: float = Field(1, ge=0, le=2)
    flow: Literal["still", "east", "west", "north", "south"] = "east"


def normalize(spec, item):
    recipe = Recipe.model_validate(item.get("recipe") or {})
    tool = recipe.tool
    if KINDS[tool] != spec["kind"]:
        raise ValueError("工坊工具与素材类型不匹配")
    if recipe.codex and tool not in (
        "idle",
        "paint",
        "refine",
        "styles",
        "props",
        "turn",
        "directions",
        "side",
    ):
        raise ValueError("此工具只支持本地处理")
    if not recipe.codex and tool in ("paint", "styles", "side"):
        raise ValueError("此工具需要选择 Codex")
    if (
        item.get("imageModel", forge.IMAGE_MODEL) != forge.IMAGE_MODEL
        or item.get("videoModel", forge.MOTION_MODE) != forge.MOTION_MODE
    ):
        raise ValueError("工坊仅支持本地处理或 Codex")
    if (tool == "refine" or tool == "world") != bool(recipe.source):
        raise ValueError("请选择对应的工坊任务")
    if tool == "refine" and recipe.codex != bool(recipe.tween or recipe.fix.strip()):
        raise ValueError("补帧、修复需要 Codex，单独质检请选择本地处理")
    if tool == "props" and recipe.labels and len(recipe.labels) != recipe.cols * recipe.rows:
        raise ValueError("道具名称数量须与网格一致")
    if tool == "styles" and (
        min([len(s.strip()) for s in [spec["prompt"], *recipe.styles]]) < 24
        or len(set(recipe.styles)) < 3
        or len(set(recipe.styles)) != len(recipe.styles)
    ):
        raise ValueError("请输入场景和 3 至 6 种不同的美术风格，每项至少 24 字")
    if tool == "idle":
        if recipe.codex != (recipe.idle.mode != "local"):
            raise ValueError("待机模式与绘制方式不匹配")
        if recipe.idle.mode == "act" and not recipe.idle.act.strip():
            raise ValueError("请填写特殊动作")
        if recipe.idle.mode == "rigid" and any(
            p.role in ("hair", "cape", "tail") for p in recipe.idle.regions
        ):
            raise ValueError("刚性模式请将附属结构框选为独立部件")
        spec["action"] = "待机"
    if tool == "paint" and (len(recipe.poses) != 6 or not spec["prompt"]):
        raise ValueError("请填写动作描述和六个关键姿势")
    if any(not s.strip() or len(s) > 180 for s in recipe.labels + recipe.styles + recipe.poses):
        raise ValueError("名称、风格和关键姿势每项需填写 1 至 180 字")
    if recipe.hand:
        left, top, right, bottom = recipe.hand
        if (
            tool != "paint"
            or not recipe.grip.strip()
            or not (0 <= left < right <= 1 and 0 <= top < bottom <= 1)
        ):
            raise ValueError("请在原图框选手部，并描述手部姿势")
    if tool == "effects" and recipe.ramp.strip():
        sprites.fx_pixelfx.parse_ramp(recipe.ramp)
    if tool == "edit" and not recipe.dots:
        raise ValueError("请在图上修改像素")
    if recipe.terrain:
        world.layout("768x512", recipe.terrain.replace("x", "b").replace(".", "g"))
    if tool == "side" and not recipe.foreground.strip():
        raise ValueError("请描述画面中凸出的前景部分")
    spec.update(
        mode="atelier",
        recipe=recipe.model_dump(mode="json"),
        imageModel=forge.IMAGE_MODEL,
        videoModel=forge.MOTION_MODE,
        fps=media.bounded(item.get("fps", 10), 4, 24),
    )
    return spec


def validate_input(conn, project, spec, reference):
    recipe = Recipe.model_validate(spec["recipe"])
    if (
        recipe.tool in ("idle", "paint", "matte", "edit", "walk", "world", "side", "effects")
        or (not recipe.codex and recipe.tool == "props")
    ) and reference is None:
        raise ValueError("请上传素材或从素材库选择")
    if recipe.tool == "effects" and (
        reference.width % recipe.cols
        or reference.height % recipe.rows
        or reference.width * reference.height > 4194304
        or recipe.cols * recipe.rows < 2
    ):
        raise ValueError("特效图集需能整除行列，至少两帧，最多 4194304 像素")
    if recipe.source:
        previous = conn.execute(
            select(jobs.c.spec)
            .join(assets, assets.c.id == jobs.c.asset)
            .where(
                jobs.c.id == recipe.source,
                jobs.c.project == project,
                jobs.c.status == "done",
                assets.c.trashed == 0,
            )
        ).scalar()
        required = "paint" if recipe.tool == "refine" else "directions"
        if not previous or json.loads(previous).get("recipe", {}).get("tool") != required:
            raise ValueError("找不到本项目内可用的源任务")
    if recipe.tool == "edit":
        import re

        if max(reference.size) > 512 or any(
            not (
                0 <= x < reference.width
                and 0 <= y < reference.height
                and re.fullmatch(r"#[0-9a-fA-F]{6}|erase", color)
            )
            for x, y, color in recipe.dots
        ):
            raise ValueError("请在不超过 512 × 512 的原图范围内编辑")
    if recipe.tool == "walk" and (reference.width % 2 or max(reference.size) > 1024):
        raise ValueError("请提供两格等宽的透明像素图，最大边长 1024")


def source_folder(root, project, source):
    import database

    with database.transaction(root) as conn:
        path = conn.scalar(
            select(jobs.c.product).where(
                jobs.c.project == project, jobs.c.id == source, jobs.c.status == "done"
            )
        )
    if not path:
        raise ValueError("源任务已失效")
    return storage.product(root, path)


def run(skill, tool, verb, target, *args):
    result = forge.run(skill, tool, *([verb] if verb else []), *args, "--output-dir", target)
    return json.loads(result.splitlines()[-1])


def raster(path):
    return media.read(path.read_bytes())


def single(path):
    return raster(path), 1, 1, 1


def frames(folder):
    return media.pack([raster(path) for path in sorted((folder / "clean").glob("*.png"))], 6)


class Workshop:
    def __init__(self, spec, out, deliver, stage):
        self.spec, self.out, self.dest, self.stage = spec, out, deliver, stage
        self.r = Recipe.model_validate(spec["recipe"])
        self.ref = out / "reference.png"
        self.look = ["--look", self.ref] if self.r.codex and self.ref.exists() else []
        self.receipts = []
        self.warnings = []

    def collect(self, info):
        for warning in info.get("warnings", []) or []:
            self.warnings.append({"id": self.r.tool, "status": "warn", "value": str(warning)})

    def image(self, folder, refs, size="1536x1024"):
        if not self.r.codex:
            raise ValueError("本地任务禁止调用图片模型")
        self.stage(f"Codex 绘制第 {len(self.receipts) + 1} 张")
        result, receipt = checkpoints.obtain(
            folder,
            forge.IMAGE_MODEL,
            [len(self.receipts), size],
            refs,
            lambda: forge.image(folder, size, refs),
        )
        self.receipts.append(receipt)
        prompts = self.dest / "prompts"
        prompts.mkdir(exist_ok=True)
        shutil.copyfile(folder / "prompt.txt", prompts / f"{len(self.receipts):02d}.txt")
        return result

    def paint_order(self, folder):
        if not self.r.codex:
            return folder / "plan.png"
        order = forge.load(folder / "ask.json")
        return self.image(
            folder, [folder / name for name in order["references"]], "x".join(map(str, order["size"]))
        )

    def directions(self):
        body = forge.load(forge.ROOT / "studio/patterns/hero.json")
        body["parts"][0]["color"] = self.r.color
        body["mirror"] = self.r.mirror
        body["look"] = self.spec["prompt"] or body["look"]
        body["moves"]["walk"]["beat"] = round(60 / self.spec["fps"])
        plan = forge.write(self.dest / "body.json", body)
        drawings = []
        sides = (
            ["s", "se", "e", "ne", "n"] if self.r.mirror else ["s", "se", "e", "ne", "n", "nw", "w", "sw"]
        )
        for i, pair in enumerate([[], *(sides[j : j + 2] for j in range(0, len(sides), 2))]):
            name = "-".join(pair) or "stand"
            self.stage("八方向 · " + name)
            ask = self.out / ("ask-" + name)
            stand = ["--stand", drawings[0]] if i else []
            options = ["--move", "walk", "--side", *pair] if i else self.look
            run(SPRITE, "eight_ways", "ask", ask, "--body", plan, *options, *stand)
            drawn = self.out / name
            self.collect(
                run(
                    SPRITE,
                    "eight_ways",
                    "read",
                    drawn,
                    "--ask",
                    ask,
                    "--painting",
                    self.paint_order(ask),
                    *stand,
                )
            )
            drawings.append(drawn)
        joined = self.dest / "figure"
        self.stage("合成八方向图集和法线")
        self.collect(run(SPRITE, "eight_ways", "join", joined, "--drawings", *drawings))
        self.preview(joined)
        cols = forge.load(joined / "set.json")["moves"]["walk"]["columns"]
        return raster(joined / "walk.png"), cols, 8, cols * 8

    def preview(self, folder):
        (self.dest / "preview").mkdir()
        shutil.copyfile(folder / "index.html", self.dest / "preview/preview.html")

    def turn(self):
        self.stage("建立正交视图")
        form = forge.load(forge.ROOT / f"studio/patterns/{self.r.form}.json")
        form["parts"][0]["color"] = self.r.color
        form["look"] = self.spec["prompt"] or form["look"]
        plan = forge.write(self.dest / "form.json", form)
        ask = self.out / "ask"
        run(SPRITE, "solid_forms", "ask", ask, "--form", plan, *self.look)
        self.collect(
            run(
                SPRITE,
                "solid_forms",
                "read",
                self.out / "solid",
                "--ask",
                ask,
                "--painting",
                self.paint_order(ask),
            )
        )
        solid = self.out / "solid" / (form["name"] + ".npz")
        for step in ("turn", "slices", "break", "page"):
            self.stage(
                {"turn": "渲染旋转序列", "slices": "导出分层", "break": "导出碎片", "page": "创建交互预览"}[
                    step
                ]
            )
            options = ["--count", self.r.angles] if step in ("turn", "page") else []
            self.collect(run(SPRITE, "solid_forms", step, self.dest / step, "--solid", solid, *options))
        self.preview(self.dest / "page")
        shutil.copyfile(solid, self.dest / solid.name)
        return raster(self.dest / "turn/lit.png"), 8, self.r.angles // 8, self.r.angles

    def effects(self):
        self.stage("检查特效透明度与边缘")
        r = self.r
        fx = sprites.fx_pixelfx
        image = raster(self.ref)
        count = r.rows * r.cols
        palette = None
        if r.ramp.strip():
            palette = np.array([ImageColor.getrgb(c) for c in fx.parse_ramp(r.ramp)], dtype=np.uint8)
        raw = []
        for frame in media.slices(image, r.cols, r.rows, count):
            data = np.asarray(frame)
            if r.unpremultiply:
                data = fx.straight_alpha(data)
            raw.append(fx.snap_frame(data, palette) if palette is not None else data)
        checks = fx.frame_checks(raw, count, palette)
        record(SPRITE, "fx_pixelfx.py", "frame_checks")
        forge.write(self.dest / "effect-qa.json", {"checks": checks})
        frames = [Image.fromarray(data) for data in raw]
        if all(frame.getbbox() for frame in frames):
            self.stage("导出特效动画")
            sprites.engine_clips(
                frames,
                self.dest / "engine",
                "effect",
                [round(1000 / self.spec["fps"])] * count,
                [frames[0].width // 2, frames[0].height // 2],
            )
        else:
            self.collect({"warnings": ["图集含空帧，已保留原帧数并跳过引擎导出。"]})
        return Image.fromarray(fx.pack_sheet(raw, r.cols)), r.cols, r.rows, count

    def props(self):
        r = self.r
        labels = [f"prop{i + 1:02}" for i in range(r.cols * r.rows)]
        source = self.ref
        if r.codex:
            prompt = (
                f"Create one pixel art prop sheet, {r.rows} rows and {r.cols} columns of equal cells. "
                "Exactly one different isolated game prop per cell, centered with 18% clear margin. "
                "Flat pure #FF00FF background. No dividers, captions, shadows or text. "
                + self.spec["prompt"]
                + " Row-major order: "
                + ", ".join(r.labels)
            )
            (self.out / "prompt.txt").write_text(prompt, encoding="utf8")
            source = self.image(self.out, [self.ref] if self.ref.exists() else [])
        self.stage("逐格识别像素、抠图和打包")
        folder = self.dest / "props"
        run(
            MAP,
            "snap_prop_sheet",
            "",
            folder,
            "--input",
            source,
            "--rows",
            r.rows,
            "--cols",
            r.cols,
            "--labels",
            ",".join(labels),
            "--key",
            "auto" if not r.codex else "magenta",
            "--colors",
            r.colors,
        )
        forge.write(folder / "names.json", dict(zip(labels, r.labels or labels, strict=True)))
        return single(folder / "sheet.png")

    def styles(self):
        self.stage("编排场景风格")
        r = self.r
        plan = {
            "view": r.view,
            "place": self.spec["prompt"],
            "manners": {f"style{i + 1}": style for i, style in enumerate(r.styles)},
        }
        if self.ref.exists():
            plan["like"] = "reference.png"
        ask = self.out / "ask"
        self.collect(
            run(MAP, "scene_words", "manners", ask, "--plan", forge.write(self.out / "plan.json", plan))
        )
        forge.write(self.dest / "styles.json", plan["manners"])
        args = []
        for row in forge.load(ask / "todo.json")["todo"]:
            folder = self.out / row["name"]
            folder.mkdir()
            shutil.copyfile(ask / row["prompt"], folder / "prompt.txt")
            path = self.dest / (row["name"] + ".png")
            raster(self.image(folder, [self.ref] if self.ref.exists() else [], row["size"])).save(path)
            args.extend(["--picture", f"{row['name']}={path}"])
        forge.run(MAP, "scene_words", "lay", *args, "--wide", 720, "--output", self.dest / "compare.png")
        return single(self.dest / "compare.png")

    def matte_image(self):
        self.stage("识别底色与清理边缘")
        im = raster(self.ref)
        if max(im.size) > 4096:
            raise ValueError("抠图素材最大边长为 4096")
        im, info = sprites.forge_matte.key_still(im, quality="soft", key=self.r.key)
        record(SPRITE, "forge_matte.py", "key_still")
        forge.write(self.dest / "matte.json", info)
        box = im.getbbox()
        if not box:
            raise ValueError("没有检测到前景，请检查底色")
        self.bounds = box
        self.original_size = im.size
        return im.crop(box)

    def pixel_sprite(self):
        im = self.matte_image()
        if im.width > im.height * 3:
            raise ValueError("请上传单个角色")
        h = self.r.height
        if im.height >= h * 3:
            paint = Image.new("RGB", (im.width + 32, im.height + 32), "#ff00ff")
            paint.paste(im, (16, 16), im)
            paint.save(self.out / "key.png")
            self.collect(
                run(
                    SPRITE,
                    "key_poses",
                    "design",
                    self.dest / "design",
                    "--painting",
                    self.out / "key.png",
                    "--rows",
                    h,
                    "--colors",
                    self.r.colors,
                )
            )
            return raster(self.dest / "design/sprite.png")
        im = im.resize((max(1, round(h * im.width / im.height)), h), Image.Resampling.NEAREST)
        im.putalpha(im.getchannel("A").point(lambda n: 255 if n >= 128 else 0))
        return im.quantize(
            colors=self.r.colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE
        ).convert("RGBA")

    def matte(self):
        return (self.pixel_sprite() if self.r.pixels else self.matte_image()), 1, 1, 1

    def edit(self):
        self.stage("应用像素修复")
        edits = [
            {"at": [x, y], "put": ["_"]}
            if color == "erase"
            else {"at": [x, y], "put": ["X"], "colors": {"X": color}}
            for x, y, color in self.r.dots
        ]
        plan = forge.write(self.dest / "edits.json", {"edits": edits})
        run(SPRITE, "pixel_edit", "apply", self.dest / "patch", "--input", self.ref, "--edits", plan)
        return single(self.dest / "patch/reference.png")

    def walk(self):
        self.stage("合成四拍步态")
        im = raster(self.ref)
        for path, part in zip(["stand.png", "step.png"], media.slices(im, 2, 1, 2), strict=True):
            part.save(self.out / path)
        dest = self.dest / "walk"
        run(
            VIDEO,
            "pixel_motion",
            "walk4",
            dest,
            "--sprite",
            self.out / "stand.png",
            "--step",
            self.out / "step.png",
            "--step-at",
            "0,0",
            "--name",
            "walk",
            "--ms",
            round(1000 / self.spec["fps"]),
        )
        return frames(dest)

    def idle(self):
        idle_motion.build(self, run)
        folder = self.dest / "motion"
        files = sorted((folder / "clean").glob("*.png"))
        if len(files) > 256:
            raise ValueError("帧数过多，请缩短待机周期")
        cols = next(n for n in (6, 8, 16) if ((len(files) + n - 1) // n) * n <= 256)
        return media.pack([raster(p) for p in files], cols)

    def motion_sheet(self, sheet, folder=None, prefix=""):
        folder = folder or (self.dest / "drawings")
        ask = self.out / (prefix + "ask-" + sheet)
        self.stage(
            {"k": "编排关键姿势", "a": "对齐关键姿势", "m": "定位需修复的帧", "b": "准备帧间过渡"}[sheet]
        )
        plan = ["--plan", folder / "plan.json"]
        self.collect(run(SPRITE, "painted_motion", "ask", ask, *plan, "--sheet", sheet))
        painting = self.paint_order(ask)
        self.stage("回读动作与对齐像素")
        self.collect(
            run(
                SPRITE,
                "painted_motion",
                "read",
                folder / sheet,
                *plan,
                "--ask",
                ask,
                "--painting",
                painting,
            )
        )

    def join(self):
        args = ["--plan", self.dest / "drawings/plan.json", "--move", "action"]
        self.stage("检查滑步、抖动与循环")
        self.collect(run(SPRITE, "painted_motion", "check", self.dest / "check", *args))
        joined = self.dest / "motion"
        self.collect(run(SPRITE, "painted_motion", "join", joined, *args))
        if self.r.hand:
            self.touch_up(joined)
        return frames(self.dest / "motion")

    def touch_up(self, joined):
        self.stage("定位手部并放大细节")
        ask = self.out / "hands"
        args = ["--plan", self.dest / "drawings/plan.json", "--set", joined]
        try:
            order = run(SPRITE, "painted_motion", "hands", ask, *args)
        except ValueError as exc:
            if "no hand was found" not in str(exc):
                raise
            self.collect({"warnings": ["未能在动作中定位手部，保留已完成的关键帧。"]})
            return
        if order["sheets"] != 1:
            self.collect({"warnings": ["手部区域过大，请缩小选区。已保留关键帧，不额外请求多张图片。"]})
            return
        shutil.copyfile(ask / "prompt-1.txt", ask / "prompt.txt")
        painting = self.image(ask, [ask / "1-hands.png"])
        updated = self.dest / "hands"
        self.collect(
            run(SPRITE, "painted_motion", "read", updated, *args, "--ask", ask, "--painting", painting)
        )
        joined.rename(self.dest / "before-hands")
        updated.rename(joined)

    def paint(self):
        sprite = self.pixel_sprite()
        folder = self.dest / "drawings"
        folder.mkdir()
        sprite.save(folder / "sprite.png")
        w, h = sprite.size
        if w < 8:
            raise ValueError("角色过窄，请检查原画与抠图底色")
        ticks = round(60 / self.spec["fps"])
        move = {
            "what": self.spec["prompt"],
            "loop": self.r.loop,
            "order": " ".join(f"a{i}:{ticks}" for i in range(1, 7)),
            "keys": self.r.poses,
        }
        if self.r.small.strip():
            move["small"] = self.r.small.strip()
        marks = {}
        if self.r.hand:
            l, t, r, b = self.bounds
            area = []
            for n, part in enumerate(self.r.hand):
                span, offset, extent = (w, l, r - l) if n % 2 == 0 else (h, t, b - t)
                area.append(
                    max(0, min(span, round((part * self.original_size[n % 2] - offset) * span / extent)))
                )
            if area[2] - area[0] < 3 or area[3] - area[1] < 3:
                raise ValueError("手部选区太小，请调整选区或提高角色高度")
            marks["hand"] = {"area": area, "hand": self.r.grip}
        forge.write(
            folder / "plan.json",
            {
                "sprite": "sprite.png",
                "who": "the original character in the reference",
                "marks": marks,
                "measure": [w // 5, 0, w - w // 5, h // 3],
                "view": "in the same view and facing as the original",
                "moves": {"action": move},
                "sheets": {"k": {"keys": "action"}, "a": {"fit": "k"}},
            },
        )
        for sheet in ("k", "a"):
            self.motion_sheet(sheet)
        return self.join()

    def refine(self, original):
        folder = self.dest / "drawings"
        shutil.copytree(original / "drawings", folder)
        path = folder / "plan.json"
        plan = forge.load(path)
        names = [f"a{i}" for i in range(1, 7)]
        if self.r.fix.strip():
            index = self.r.frame - 1
            plan["sheets"]["m"] = {
                "mend": names[max(0, index - 1) : index + 2],
                "wrong": {names[index]: self.r.fix},
            }
            forge.write(path, plan)
            self.motion_sheet("m")
            names[index] = "m1"
        move = plan["moves"]["action"]
        if self.r.tween:
            pairs = list(zip(names, names[1:] + (names[:1] if move["loop"] else [])))
            plan["sheets"]["b"] = {
                "between": [
                    {"from": a, "to": b, "say": "follow the arc of the movement naturally"}
                    for a, b in pairs
                ]
            }
            forge.write(path, plan)
            self.motion_sheet("b")
            names = [
                n
                for i, name in enumerate(names)
                for n in ([name, f"b{i + 1}"] if i < len(pairs) else [name])
            ]
        move["order"] = " ".join(f"{n}:{round(60 / self.spec['fps'])}" for n in names)
        forge.write(path, plan)
        return self.join()

    def side(self):
        self.stage("准备横版场景贴图")
        size = tuple(map(int, self.spec["size"].split("x")))
        im = raster(self.ref)
        target = ImageOps.contain(im, size)
        key = "magenta" if self.r.key == "auto" else self.r.key
        board = Image.new("RGB", size, {"magenta": "#ff00ff", "green": "#00ff00", "blue": "#0000ff"}[key])
        board.paste(target, ((size[0] - target.width) // 2, (size[1] - target.height) // 2), target)
        ref = self.dest / "front.png"
        board.save(ref)
        ask = self.dest / "maps"
        run(
            MAP,
            "side_view",
            "ask",
            ask,
            "--painting",
            ref,
            "--key",
            key,
            "--part",
            "182=" + self.r.foreground,
            "--shines=" + self.r.shines,
        )
        for name in ["depth", "light"] if self.r.shines.strip() else ["depth"]:
            folder = self.out / name
            folder.mkdir()
            shutil.copyfile(ask / (name + ".txt"), folder / "prompt.txt")
            result = raster(self.image(folder, [ref], self.spec["size"]))
            result.resize(size, Image.Resampling.NEAREST).save(self.dest / (name + ".png"))
        return single(self.dest / "depth.png")

    def world(self, original):
        self.stage("绑定八方向角色与碰撞区域")
        shutil.copytree(original / "figure", self.dest / "figure")
        ground = ImageOps.fit(raster(self.ref).convert("RGB"), (480, 320), method=Image.Resampling.LANCZOS)
        ground.save(self.dest / "ground.png")
        grid = self.r.terrain or ("s" + "." * 94 + "e")

        def center(code):
            index = grid.index(code)
            return [index % 12 * 40 + 20, index // 12 * 40 + 20]

        land = []
        for i, cell in enumerate(grid):
            if cell in "xw":
                x, y = i % 12 * 40, i // 12 * 40
                land.append(
                    {
                        "kind": "wall" if cell == "x" else "lake",
                        "smooth": False,
                        "area": [[x, y], [x + 40, y], [x + 40, y + 40], [x, y + 40]],
                    }
                )
        plan = forge.write(
            self.dest / "map.json",
            {
                "name": "world",
                "size": [480, 320],
                "view": 180,
                "start": center("s"),
                "manner": {
                    "words": "Use the colours, forms, edges and tones of the supplied ground without changing its composition.",
                    "picture": "ground.png",
                },
                "kinds": {
                    "road": {"plan": "#a8b973", "words": "passable ground"},
                    "wall": {"plan": "#703f35", "words": "impassable ground", "walk": False},
                },
                "base": "road",
                "land": land,
                "places": {"goal": center("e")},
                "figures": {"hero": {"set": "figure", "speed": 78}},
            },
        )
        if "w" in grid:
            self.stage("生成水面与流向数据")
            data = forge.load(plan)
            data["water"] = world.surface(ground, grid, self.r, self.dest)
            data["kinds"]["lake"] = {"liquid": True}
            forge.write(plan, data)
        args = ["--map", plan, "--ground", self.dest, "--things", self.dest]
        report = run(MAP, "top_down", "pack", self.dest / "world", *args)
        self.collect(report)
        for problem in report.get("problems", []):
            self.warnings.append({"id": "map_walk", "status": "fail", "value": problem})
        self.stage("导出地图和可试玩页面")
        self.collect(run(MAP, "top_down", "bundle", self.dest / "bundle", *args))
        (self.dest / "preview").mkdir()
        forge.run(
            MAP,
            "top_down",
            "build",
            "--data",
            self.dest / "world",
            "--output",
            self.dest / "preview/preview.html",
        )
        if self.r.split:
            self.stage("导出分块与通道检查")
            world.chunks(grid, 12, 40, self.r.split, self.dest, raster(self.dest / "bundle/ground.png"))
        return single(self.dest / ("world/world-map.png" if "w" in grid else "ground.png"))


def build(root, project, spec, out, deliver, stage):
    w = Workshop(spec, out, deliver, stage)
    r = w.r
    stage("准备工坊素材")
    if r.source:
        result = getattr(w, r.tool)(source_folder(root, project, r.source))
    else:
        result = getattr(w, r.tool)()
    native = {
        "turn": "turn",
        "directions": "figure",
        "paint": "motion",
        "refine": "motion",
        "idle": "motion",
    }.get(r.tool)
    if native:
        stage("导出 Aseprite 与 Godot 动画")
        forge.run(
            SPRITE,
            "build_animation_clips",
            "--manifest",
            deliver / native / "clips.json",
            "--output-dir",
            deliver / "compiled",
            "--no-reviews",
        )
        sprites.export(deliver / "compiled/animation-clips.json", deliver / "engine", native)
    forge.write(deliver / "recipe.json", spec["recipe"])
    if w.receipts:
        forge.write(
            deliver / "generation.json",
            {
                "route": "local:codex-cli",
                "model": forge.IMAGE_MODEL,
                "estimateUsd": 0,
                "requests": w.receipts,
            },
        )
    if w.warnings:
        forge.write(deliver / "atelier-qa.json", {"checks": w.warnings})
    return result
