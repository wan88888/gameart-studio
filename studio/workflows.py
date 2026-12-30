"""Adapt Forge's documented workflows to safe, fixed server operations.

Markdown is source material, never executable. Only the explicit Python adapters
invoke tools. Keep the exact guide revisions and invoked commands with the output.
"""

import hashlib
import re
from contextlib import contextmanager
from contextvars import ContextVar

from forge import SKILLS, load, write

SPRITE = "generate2dsprite"
MEDIA = "generate2dmedia"
VIDEO = "video2dsprite"
MAP = "generate2dmap"
CODE = "codeart2d"
# Selected SKILL.md sections, adapted into the Studio review checklist.
GUIDES = {
    SPRITE: {
        "Master still": "检查身份特征、朝向、全身轮廓及画布留白。",
        "Generate (image routes)": "核对分格引导图，确认画面未残留辅助线或色块。",
        "Pipeline": "核对透明边缘、分格、比例和锚点。",
        "Acceptance": "按游戏显示尺寸检查主体，在深浅两种底色下检查边缘。",
    },
    VIDEO: {
        "A whole sprite set": "检查同一原画的动作、方向与角色一致性。",
        "Pipeline (one clip)": "查看抽帧结果，核对抠图和配准前后的主体位置。",
        "Motion and geometry rules": "核对落脚点、腾空位移、循环接缝和单次动作节奏。",
        "Runtime and acceptance": "检查图集、时长、锚点、运行时清单及解码校验。",
    },
    MAP: {
        "Plan before art": "先确认视角、画布与玩法布局。",
        "Pipeline": "核对底图尺寸以及导出后的地图或地形文件。",
        "Acceptance": "检查地形拼接或地图图层，试玩时核对碰撞、遮挡和通路。",
    },
    CODE: {
        "Pipeline": "程序化绘制，不调用图片模型。检查命中时刻与粒子范围。",
        "Acceptance": "在游戏尺寸检查效果边缘和帧间变化。",
    },
    MEDIA: {
        "Generate": "核对生成通道、参考图、尺寸与请求回执。",
    },
}
_current = ContextVar("forge_workflow", default=None)


def extract(skill, fields):
    file = SKILLS / skill / "SKILL.md"
    raw = file.read_bytes()
    sections = re.split(r"^## ", raw.decode("utf8"), flags=re.MULTILINE)[1:]
    steps = []
    for key in fields:
        section = next((s for s in sections if s.startswith(key)), None)
        if section is None:
            raise ValueError(f"{skill} 的 SKILL.md 已变更，请更新 {key} 适配")
        heading, _, body = section.partition("\n")
        steps.append(
            {
                "section": heading,
                "review": GUIDES[skill][key],
                "tools": sorted(set(re.findall(r"\b([a-z0-9_]+\.py)\b", body))),
            }
        )
    return {"skill": skill, "sha256": hashlib.sha256(raw).hexdigest(), "rules": steps}


def sources(spec):
    mode, kind = spec["mode"], spec["kind"]
    if mode == "atelier":
        r = spec["recipe"]
        if r["codex"]:
            yield extract(MEDIA, ["Generate"])
        if r["tool"] in ("styles", "props", "world", "side"):
            yield extract(MAP, GUIDES[MAP])
        if r["tool"] not in ("styles", "props", "side"):
            yield extract(SPRITE, ["Pipeline", "Acceptance"])
        if r["tool"] in ("walk","idle"):
            yield extract(VIDEO, ["Motion and geometry rules", "Runtime and acceptance"])
        return
    if mode not in ("fx", "map", "video"):
        yield extract(MEDIA, ["Generate"])
    if kind == "scene":
        yield extract(MAP, GUIDES[MAP])
        return
    if mode == "fx":
        yield extract(CODE, GUIDES[CODE])
    master = kind in ("character", "item") or (kind == "animation" and mode in ("ai", "i2v"))
    sections = ["Master still"] if master else []
    if mode == "sequence" or (kind == "animation" and mode == "ai"):
        sections.append("Generate (image routes)")
    yield extract(SPRITE, sections + ["Pipeline", "Acceptance"])
    if kind == "animation" or mode in ("sequence", "fx"):
        keys = ["Motion and geometry rules", "Runtime and acceptance"]
        if kind == "animation":
            keys.insert(0, "Pipeline (one clip)" if mode == "video" else "A whole sprite set")
        if mode == "i2v":
            keys.insert(1, "Pipeline (one clip)")
        yield extract(VIDEO, keys)


def map_prompt(spec, has_reference):
    name = "references/layered-map-contract.md"
    root = SKILLS / MAP
    if name not in (root / "SKILL.md").read_text(encoding="utf8"):
        raise ValueError("地图工作流中的分层契约已变更")
    raw = (root / name).read_bytes()
    block = re.search(
        r"^## Generation\n(?:(?!^## ).)*?^```text\n(.*?)^```", raw.decode(), re.MULTILINE | re.DOTALL
    )
    if not block:
        raise ValueError("地图工作流缺少底图模板")
    text = block[1].replace("[camera/style]", spec["view"] + " / " + spec["style"])
    text = text.replace("[road, river, bridge anchor, entrances]", "roads, water and blocked regions")
    text = text.replace("[areas]", "space at the road edges").replace(
        "[gameplay scale]", "64 pixels per tile"
    )
    text = text.replace("attached accepted master", "first reference")
    if not has_reference:
        text = "\n".join(line for line in text.splitlines() if "first reference" not in line)
    trace = _current.get()
    if trace is not None:
        trace["template"] = {
            "file": MAP + "/" + name,
            "section": "Generation",
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
    return text


def record(skill, tool, step="", status="ok"):
    trace = _current.get()
    if trace is not None:
        trace["steps"].append({"skill": skill, "tool": tool, "step": step, "status": status})


def findings(directory):
    """Keep machine findings separate from human sign-off. Retain original QA files."""
    for path in sorted(directory.rglob("*.json")):
        if path.name in {"asset.json", "workflow.json", "spec.json", "set_plan.json"}:
            continue
        doc = load(path)
        if not isinstance(doc, dict):
            continue
        envelope = doc.get("qa")
        for report in (doc, envelope):
            if not isinstance(report, dict):
                continue
            for check in report.get("checks", []) or []:
                if isinstance(check, dict) and check.get("status") in {"warn", "fail"}:
                    yield {"file": path.relative_to(directory).as_posix(), "check": check}
        if path.name == "master.json":
            for message in doc.get("warnings", []):
                yield {
                    "file": path.relative_to(directory).as_posix(),
                    "check": {"id": "master", "status": "warn", "value": message},
                }


@contextmanager
def tracking(spec, out):
    trace = {"schema": "studio.workflow.v1", "guides": list(sources(spec)), "steps": []}
    token = _current.set(trace)
    try:
        yield trace
        if (out / "generation.json").is_file():
            trace["generation"] = load(out / "generation.json")
        trace["findings"] = list(findings(out))
        statuses = {f["check"]["status"] for f in trace["findings"]}
        trace["qc"] = "fail" if "fail" in statuses else "warn" if statuses else "clear"
        trace["status"] = "needs-visual-review"
        write(out / "workflow.json", trace)
    finally:
        _current.reset(token)
