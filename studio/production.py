"""Project recipes are resolved and frozen once at submission, never at retry."""

import json
import time
import uuid
from typing import Literal

from database import assets, jobs, presets, reviews, users
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select


class Layer(BaseModel):
    asset: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    scale: float = Field(ge=0.05, le=4)
    flip: bool = False
    fps: int = Field(ge=1, le=30)
    opacity: float = Field(ge=0, le=1)


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = ""
    version: int = 0
    kind: Literal["style", "profile", "prompt", "flow", "stage"]
    name: str = Field(min_length=1, max_length=48)
    text: str = Field(default="", max_length=1200)
    avoid: str = Field(default="", max_length=300)
    palette: list[str] = Field(default_factory=list, max_length=12)
    baseStyle: str = Field(default="", max_length=48)
    size: Literal["", "1024x1024", "1024x1536", "1536x1024"] = ""
    reference: str = ""
    side: str = ""
    back: str = ""
    costume: str = Field(default="", max_length=300)
    steps: list[Literal["slice", "cutout", "trim", "scale", "align"]] = Field(
        default_factory=list, max_length=5
    )
    cols: int = Field(default=1, ge=1, le=32)
    rows: int = Field(default=1, ge=1, le=32)
    scale: int = Field(default=100, ge=10, le=400)
    tolerance: int = Field(default=32, ge=0, le=180)
    output: Literal["zip", "gif", "engine"] = "zip"
    layers: list[Layer] = Field(default_factory=list, max_length=10)


def now():
    return int(time.time() * 1000)


def asset_row(conn, project, uid, lock=False):
    stmt = select(assets).where(assets.c.id == uid, assets.c.project == project, assets.c.trashed == 0)
    row = conn.execute(stmt.with_for_update() if lock else stmt).mappings().first()
    if not row:
        raise ValueError("素材不存在、在回收站中或属于其他项目")
    return row


def entry(row):
    return {
        **json.loads(row["body"]),
        "id": row["id"],
        "name": row["name"],
        "kind": row["kind"],
        "version": row["version"],
        "star": row["star"],
        "updated": row["updated"],
    }


def catalog(conn, project):
    return [
        entry(r)
        for r in conn.execute(
            select(presets)
            .where(presets.c.project == project)
            .order_by(presets.c.star.desc(), presets.c.updated.desc())
        ).mappings()
    ]


def save(conn, project, recipe):
    import re

    if any(not re.fullmatch("#[0-9a-fA-F]{6}", c) for c in recipe.palette):
        raise ValueError("颜色请使用 #RRGGBB 格式")
    if recipe.kind == "profile" and not recipe.reference:
        raise ValueError("请选择固定的角色原画")
    if recipe.kind == "prompt" and not recipe.text:
        raise ValueError("请填写提示词")
    if recipe.kind == "stage" and not recipe.layers:
        raise ValueError("请先添加预览图层")
    if len(set(recipe.steps)) != len(recipe.steps) or recipe.cols * recipe.rows > 256:
        raise ValueError("工作流步骤不可重复，网格最多 256 帧")
    if "slice" in recipe.steps and recipe.steps[0] != "slice":
        raise ValueError("请先切图再处理各帧")
    for uid in [recipe.reference, recipe.side, recipe.back]:
        if uid and asset_row(conn, project, uid)["count"] != 1:
            raise ValueError("原画和风格参考需要单张素材")
    for layer in recipe.layers:
        asset_row(conn, project, layer.asset)
    value = recipe.model_dump(exclude={"id", "kind", "name", "version"})
    uid = recipe.id or uuid.uuid4().hex
    args = {"body": json.dumps(value, ensure_ascii=False), "name": recipe.name, "updated": now()}
    if recipe.id:
        if not conn.execute(
            presets.update()
            .where(
                presets.c.id == uid,
                presets.c.project == project,
                presets.c.kind == recipe.kind,
                presets.c.version == recipe.version,
            )
            .values(**args, version=recipe.version + 1)
        ).rowcount:
            raise ValueError("模板已被修改或删除，请重新加载后再编辑")
    else:
        conn.execute(
            presets.insert().values(**args, id=uid, project=project, kind=recipe.kind, version=1, star=0)
        )
    return {"id": uid}


def resolve(conn, project, item):
    data = {}
    frozen = {}
    if item.get("replay"):
        saved = conn.execute(
            select(jobs.c.spec, jobs.c.asset).where(jobs.c.id == item["replay"], jobs.c.project == project)
        ).first()
        if not saved:
            raise ValueError("原任务不存在")
        if saved.asset:
            source = asset_row(conn, project, saved.asset)
        if item.get("revisionOf") and (
            not saved.asset or source["family"] != asset_row(conn, project, item["revisionOf"])["family"]
        ):
            raise ValueError("原任务与修改版本不匹配")
        frozen = json.loads(saved.spec).get("production", {})
    for kind in ("style", "profile", "prompt", "flow"):
        uid = item.get(kind + "Id")
        if not uid:
            continue
        if frozen.get(kind, {}).get("id") == uid:
            data[kind] = frozen[kind]
            continue
        row = (
            conn.execute(
                select(presets).where(
                    presets.c.project == project, presets.c.id == uid, presets.c.kind == kind
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise ValueError("所选模板已删除或不属于该项目")
        data[kind] = entry(row)
    spec = dict(item)
    if item.get("revisionOf"):
        old = asset_row(conn, project, item["revisionOf"])
        if old["kind"] != item["kind"]:
            raise ValueError("新版本须保持素材类型一致")
        data["family"] = old["family"]
    if item.get("link"):
        data["link"] = item["link"]
    if not data:
        return spec, {}
    brief = item.get("prompt", "").strip()
    data["brief"] = brief
    parts = [brief]
    if "prompt" in data:
        tpl = data["prompt"]["text"]
        parts = [tpl.replace("{描述}", brief)] if "{描述}" in tpl else [tpl, brief]
    style = data.get("style", {})
    if style.get("baseStyle"):
        spec["style"] = style["baseStyle"]
    if style.get("size") and item["kind"] != "animation" and item.get("mode") != "sequence":
        spec["size"] = style["size"]
    if "profile" in data and item["kind"] not in ("animation", "character"):
        raise ValueError("角色档案仅适用于角色与动画")
    for kind in ("style", "profile"):
        if kind not in data:
            continue
        p = data[kind]
        parts.extend([("美术方向" if kind == "style" else "角色身份") + "：" + p["name"] + " " + p["text"]])
        if p["costume"]:
            parts.append("固定服装：" + p["costume"])
        if p["palette"]:
            parts.append("固定色板：" + " ".join(p["palette"]))
        if p["avoid"]:
            parts.append("避免：" + p["avoid"])
    if "profile" in data:
        p = data["profile"]
        view = spec.get("view", "")
        selected = (p["back"] if "背" in view else p["side"] if "侧" in view else "") or p["reference"]
        asset_row(conn, project, selected)
        data["identity"] = selected
    if style.get("reference"):
        asset_row(conn, project, style["reference"])
    spec["prompt"] = "。".join(v for v in parts if v)
    if len(spec["prompt"]) > 1200:
        raise ValueError("合并模板后提示词超过 1200 字，请缩短")
    return spec, data


def history(conn, project, asset):
    return [
        json.loads(raw)
        for raw in conn.scalars(
            select(reviews.c.body)
            .where(reviews.c.project == project, reviews.c.asset == asset)
            .order_by(reviews.c.seq)
        )
    ]


def review(conn, project, asset, action, note, assignee, actor, mark=None):
    import playmix

    item = asset_row(conn, project, asset, True)
    events = history(conn, project, asset)
    last = events[-1] if events else {}
    state = last.get("verdict", "pending")
    if action == "comment" and not note.strip():
        raise ValueError("请填写批注")
    if action == "revise" and not note.strip():
        raise ValueError("请填写修改意见")
    if state == "accepted" and action not in ("pending", "comment"):
        raise ValueError("已确认的版本须先撤销审核")
    if action == "submit" and assignee:
        valid = (
            assignee == "本机工作区"
            if actor and not actor.get("team", True)
            else conn.scalar(select(users.c.id).where(users.c.name == assignee, users.c.role != "viewer"))
        )
        if not valid:
            raise ValueError("请选择有审核权限的成员")
    event = {
        "action": action,
        "verdict": state if action == "comment" else "submitted" if action == "submit" else action,
        "actor": actor["name"] if actor else "本机工作区",
        "note": note.strip()[:400],
        "time": now(),
        "assignee": assignee if action == "submit" else last.get("assignee", ""),
    }
    if mark:
        if mark["frame"] > item["count"] or not note.strip():
            raise ValueError("请检查批注帧号并填写意见")
        event["mark"] = mark
    if event["verdict"] != "accepted":
        conn.execute(assets.update().where(assets.c.id == asset).values(delivery=0))
    raw = json.dumps(event, ensure_ascii=False)
    conn.execute(
        reviews.insert().values(
            id=uuid.uuid4().hex, asset=asset, project=project, seq=len(events) + 1, body=raw
        )
    )
    conn.execute(jobs.update().where(jobs.c.project == project, jobs.c.asset == asset).values(review=raw))
    if action != "comment":
        playmix.emit(conn, project, "asset." + event["verdict"], asset=asset, version=item["version"])
    return event
