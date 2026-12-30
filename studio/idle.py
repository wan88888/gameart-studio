"""Build living_idle plans exclusively from normalized, bounded Studio controls."""

import math
import shutil
from itertools import pairwise
from typing import Literal

import forge
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["head", "feet", "eye", "tail", "cape", "hair", "piece"]
    box: tuple[float, float, float, float]
    root: Literal["top", "left", "right", "bottom"] = "top"
    swing: int = Field(2, ge=1, le=8)
    lag: int = Field(10, ge=0, le=30)

    @model_validator(mode="after")
    def check(self):
        l, t, r, b = self.box
        if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
            raise ValueError("请重新框选部件")
        return self


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["local", "breath", "act", "rigid"] = "local"
    body: Literal["human", "animal", "monster", "machine"] = "human"
    period: int = Field(2400, ge=1000, le=5000)
    interval: int = Field(3, ge=1, le=5)
    act: str = Field("", max_length=120)
    amount: int = Field(70, ge=30, le=100)
    head: bool = True
    feet: bool = True
    blinkAt: int = Field(60, ge=10, le=90)
    regions: list[Region] = Field(default_factory=list, max_length=24)


def bounds(w, size, box):
    left, top, right, bottom = w.bounds
    result = []
    for i, v in enumerate(box):
        limit, start, extent = (size[0], left, right - left) if i % 2 == 0 else (size[1], top, bottom - top)
        result.append(max(0, min(limit, round((v * w.original_size[i % 2] - start) * limit / extent))))
    l, t, r, b = result
    if min(r - l, b - t) < 1:
        raise ValueError("部件位于主体外或过小，请放大选区")
    return result


def blink(image, boxes, at):
    edits = {"half": [], "shut": [], "at": at}
    for l, t, r, b in boxes:
        if b - t < 2:
            raise ValueError("眼睛选区至少需要两行像素")
        patch = np.asarray(image)[t:b, l:r]
        visible = patch[patch[..., 3] > 0, :3]
        if not len(visible):
            raise ValueError("眼睛选区没有像素")
        rim = np.asarray(image)[max(0, t - 2) : t, l:r]
        skin = rim[rim[..., 3] > 0, :3]
        colors = {
            "s": "#" + bytes(np.median(skin if len(skin) else visible, axis=0).astype(np.uint8)).hex(),
            "k": "#" + bytes(visible[visible.sum(1).argmin()]).hex(),
        }
        for key, n in (("half", max(1, (b - t) // 2)), ("shut", b - t)):
            edits[key].append(
                {"put": ["s" * (r - l)] * (n - 1) + ["k" * (r - l)], "at": [l, t], "colors": colors}
            )
    return edits


def prepare(w, run):
    cfg = w.r.idle
    image = w.pixel_sprite()
    width, height = image.size
    image.save(w.dest / "sprite.png")
    ticks = round(cfg.period * 0.06)
    course = ["breath"] * (cfg.interval if cfg.mode == "act" else 1)
    if cfg.mode == "act":
        course.append("act")
    sets = {name: "set-" + name for name in dict.fromkeys(course)}
    # Keep atlases within the editor's 256-cell and 16 MP limits.
    budget = min(240, 12000000 // ((width + 12) * (height + 12)))
    every = max(2, round(60 / w.spec["fps"]), math.ceil(ticks * len(course) / budget))
    if every > 12:
        raise ValueError("动画过长，请降低角色高度、呼吸周期或特殊动作间隔")
    regions = [(p, bounds(w, image.size, p.box)) for p in cfg.regions]

    def boxes(role):
        return [box for p, box in regions if p.role == role]

    parts = {}
    plan = {"sprite": "sprite.png", "sets": sets, "parts": parts, "course": course, "every": every}
    if cfg.mode == "rigid":
        parts["body"] = {"area": [0, 0, width, height]}
        plan.update(carry=list(sets), amount=cfg.amount / 100)
    if cfg.head:
        parts["head"] = {"area": boxes("head") or [[0, 0, width, round(height * 0.30)]]}
    if cfg.feet:
        parts["boots"] = {
            "area": boxes("feet") or [[0, round(height * 0.87), width, height]],
            "still": True,
        }
    if not parts:
        parts["body"] = {"area": [0, 0, width, height], "shown": False}
    if boxes("eye"):
        if not cfg.head:
            raise ValueError("眨眼需要开启面部锁定")
        head = parts["head"]["area"]
        if any(
            not any(a <= l and c <= t and d >= r and f >= b for a, c, d, f in head)
            for l, t, r, b in boxes("eye")
        ):
            raise ValueError("眼睛必须在头部选区内，请框选包含眼睛的头部")
        plan["lids"] = blink(image, boxes("eye"), [round(ticks * cfg.blinkAt / 100)])
    for i, (part, box) in enumerate(regions):
        if part.role in ("feet", "head", "eye"):
            continue
        if part.role == "piece":
            parts[f"piece{i}"] = {"area": box, "late": part.lag}
            continue
        l, t, r, b = box
        x, y = (l + r - 1) // 2, (t + b - 1) // 2
        root = {"left": [l, y], "right": [r - 1, y], "top": [x, t], "bottom": [x, b - 1]}[part.root]
        holder = "head" if cfg.head and part.role != "tail" else "hip"
        if holder == "hip" and holder not in parts:
            parts[holder] = {
                "area": [width // 3, height // 3, max(width // 3 + 1, 2 * width // 3), 2 * height // 3],
                "shown": False,
            }
        parts[f"{part.role}{i}"] = {
            "area": box,
            "hangs": holder,
            "late": part.lag,
            "root": root,
            "beat": ticks,
            "behind": part.role != "hair",
            "sway": {
                "swing": part.swing,
                "way": [0.15, 1] if part.root in ("left", "right") else [1, 0.15],
            },
        }
    path = forge.write(w.dest / "idle.json", plan)
    w.collect(run("generate2dsprite", "living_idle", "parts", w.dest / "parts", "--parts", path))
    return path, plan, ticks, image.size


def painted(w, run, name, target, ticks, size):
    cfg = w.r.idle
    folder = w.dest / ("drawings-" + name)
    folder.mkdir()
    shutil.copyfile(w.dest / "parts/base.png", folder / "sprite.png")
    what = "A small whole-body breath, keep the feet planted" if name == "breath" else cfg.act.strip()
    phases = (
        ["lungs full", "begin to exhale", "settle lower", "lungs empty", "inhale", "almost full"]
        if name == "breath"
        else [
            "resting stance",
            "gather",
            "begin the gesture",
            "peak of the gesture",
            "follow through",
            "return to rest",
        ]
    )
    edges = [round(ticks * t / 10) for t in (0, 3, 4, 5, 8, 9, 10)]
    move = {
        "what": what,
        "loop": True,
        "keys": [f"{what}, {phase}" for phase in phases],
        "order": " ".join(f"a{i + 1}:{b - a}" for i, (a, b) in enumerate(pairwise(edges))),
    }
    if name == "breath":
        move["small"] = w.r.small.strip() or "the head sinks by only a quarter of its height"
    width, height = size
    plan = forge.write(
        folder / "plan.json",
        {
            "sprite": "sprite.png",
            "who": f"the original {cfg.body} in the reference. " + w.spec["prompt"],
            "view": "the same view as the original",
            "measure": [width // 5, 0, width - width // 5, height // 3],
            "moves": {"action": move},
            "sheets": {"k": {"keys": "action"}, "a": {"fit": "k"}},
        },
    )
    for sheet in ("k", "a"):
        w.motion_sheet(sheet, folder, name)
    args = ["--plan", plan, "--move", "action"]
    for verb, out in (("check", w.dest / ("check-" + name)), ("join", target)):
        w.collect(run("generate2dsprite", "painted_motion", verb, out, *args))


def build(w, run):
    w.stage("检查待机部件与眼睛选区")
    path, plan, ticks, size = prepare(w, run)
    for name, subdir in plan["sets"].items():
        if w.r.codex:
            w.stage("绘制全身呼吸" if name == "breath" else "绘制特殊动作")
            painted(w, run, name, w.dest / subdir, ticks, size)
        else:
            w.stage("本地合成呼吸")
            half = w.r.idle.period // 2
            run(
                forge.VIDEO,
                "pixel_motion",
                "breath",
                w.dest / subdir,
                "--sprite",
                w.dest / "parts/base.png",
                "--name",
                "idle",
                "--ms-list",
                f"{half},{w.r.idle.period - half}",
                "--no-package",
            )
    w.stage("合成待机、部件与运动热力图")
    w.collect(run("generate2dsprite", "living_idle", "join", w.dest / "motion", "--parts", path))
