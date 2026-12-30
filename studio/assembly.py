"""Bounded spreadsheet import and deterministic image processing recipes."""

import csv
import io
import zipfile

import media
import motion
import openpyxl
import production
from openpyxl.styles import Font, PatternFill
from PIL import Image

HEADERS = [
    "名称",
    "类型",
    "描述",
    "动作",
    "关联角色",
    "视角",
    "尺寸",
    "风格模板",
    "角色档案",
    "提示词模板",
    "工作流",
]
KINDS = {v: k for k, v in media.KINDS.items()}
KINDS["界面"] = "ui"
VIEWS = {
    "character": ["正面全身", "侧面全身", "四分之三视角", "背面全身"],
    "animation": ["跟随参考图", "侧面", "正面", "背面"],
    "scene": ["横版背景", "俯视地图", "等距场景", "无缝地形"],
    "item": ["道具图标", "金币", "宝箱", "消除元素", "药水"],
    "effect": motion.FX,
    "ui": ["按钮", "弹窗", "图标", "进度条", "面板"],
}
SAMPLE = [
    ["森林精灵", "角色", "浅绿斗篷、圆形背包", "", "", "正面全身"],
    ["森林精灵动作", "动画", "动作轻盈", "待机、奔跑", "森林精灵"],
    ["补给箱", "道具", "橡木宝箱，黄铜锁扣"],
    ["星光", "程序特效", "金色星光", "", "", "奖励特效"],
]


def template():
    book = openpyxl.Workbook()
    page = book.active
    page.title = "批量生成"
    page.append(HEADERS)
    for row in SAMPLE:
        page.append(row)
    for cell in page[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="DA642D")
        page.column_dimensions[cell.column_letter].width = 36 if cell.value == "描述" else 20
    page.freeze_panes = "A2"
    help_page = book.create_sheet("填写说明")
    for tip in [
        "类型：" + "、".join([*KINDS, "程序特效"]),
        "动作：" + "、".join(motion.ACTIONS),
        "每个动作生成一项，多个动作用顿号隔开。",
        "关联角色填写同表唯一角色名称，或直接填写角色档案。",
        "各模板列填写当前项目中的名称。尺寸用小写 x 分隔。",
        "只处理首个工作表，最多 100 项。请勿使用公式。",
        *(media.KINDS[k] + "可用视角：" + "、".join(values) for k, values in VIEWS.items()),
    ]:
        help_page.append([tip])
    help_page.column_dimensions["A"].width = 90
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


def read_rows(raw):
    if len(raw) > 2_000_000:
        raise ValueError("表格不能超过 2 MB")
    if raw.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) > 250 or sum(f.file_size for f in z.infolist()) > 12_000_000:
                raise ValueError("表格解压后过大")
        book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, keep_links=False, data_only=False)
        try:
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            for i, row in enumerate(sheet.iter_rows(max_col=len(HEADERS) + 1)):
                if i > 101:
                    raise ValueError("表格超过 100 行")
                if any(c.data_type == "f" for c in row):
                    raise ValueError(f"第 {i + 1} 行含公式，请粘贴为值")
                yield [str(c.value or "").strip() for c in row]
        finally:
            book.close()
    else:
        yield from csv.reader(io.StringIO(raw.decode("utf-8-sig")))


def parse(conn, project, raw):
    catalog = {(v["kind"], v["name"]): v["id"] for v in production.catalog(conn, project)}
    try:
        rows = read_rows(raw)
        headers = [v.strip() for v in next(rows)]
        if (
            not {"名称", "类型"}.issubset(headers)
            or any(h and h not in HEADERS for h in headers)
            or len(set(filter(None, headers))) != len(list(filter(None, headers)))
        ):
            raise ValueError("请使用模板表头，名称和类型必填")
        items = []
        for n, row in enumerate(rows, 2):
            if n > 101:
                raise ValueError("表格超过 100 行")
            if not any(row):
                continue
            data = dict(zip(headers, [v.strip() for v in row], strict=False))
            if data.get("") or any(row[len(headers) :]):
                raise ValueError(f"第 {n} 行有无标题内容")
            name = data.get("名称", "")
            kind = KINDS.get(data.get("类型"))
            fx = data.get("类型") == "程序特效"
            if fx:
                kind = "effect"
            if not name or len(name) > 40 or not kind:
                raise ValueError(f"第 {n} 行名称或类型无效")
            item = {
                "name": name,
                "kind": kind,
                "mode": "fx" if fx else "ai",
                "size": data.get("尺寸") or "1024x1024",
                "view": data.get("视角") or VIEWS[kind][0],
                "style": "像素风",
                "prompt": data.get("描述", ""),
                "link": data.get("关联角色", ""),
            }
            if item["view"] not in VIEWS[kind]:
                raise ValueError(f"第 {n} 行的视角不适用于该类型，请查看模板填写说明")
            if kind != "animation" and (item["link"] or data.get("动作")):
                raise ValueError(f"第 {n} 行仅动画可填写动作和关联角色")
            if item["size"] not in media.SIZES or len(item["prompt"]) > 1200:
                raise ValueError(f"第 {n} 行尺寸或描述无效")
            for label, key in zip(HEADERS[7:], ("style", "profile", "prompt", "flow"), strict=True):
                if data.get(label):
                    uid = catalog.get((key, data[label]))
                    if not uid:
                        raise ValueError(f"第 {n} 行找不到{label}「{data[label]}」")
                    item[key + "Id"] = uid
            if item["link"] and item.get("profileId"):
                raise ValueError(f"第 {n} 行请在关联角色、角色档案中选择一种")
            if fx and (item.get("styleId") or item.get("promptId")):
                raise ValueError(f"第 {n} 行程序特效不使用风格和提示词模板")
            try:
                production.resolve(conn, project, item)
            except ValueError as exc:
                raise ValueError(f"第 {n} 行：{exc}") from exc
            if not fx and not any(
                item.get(k) for k in ("prompt", "link", "profileId", "promptId", "styleId")
            ):
                raise ValueError(f"第 {n} 行需要描述、模板或角色")
            if kind == "animation":
                actions = data.get("动作", "").replace(",", "、").replace("，", "、").split("、")
                for action in actions:
                    if action.strip() not in motion.ACTIONS:
                        raise ValueError(f"第 {n} 行动作无效")
                    items.append({**item, "name": name + " · " + action.strip(), "action": action.strip()})
            else:
                items.append(item)
            if len(items) > 100:
                raise ValueError("展开动作后超过 100 项")
        if not items:
            raise ValueError("表格中没有任务")
        names = [v["name"] for v in items if v["kind"] == "character"]
        for v in items:
            if v["kind"] == "animation" and not v.get("profileId") and names.count(v["link"]) != 1:
                raise ValueError(v["name"] + " 请填写唯一关联角色名称或角色档案")
        return items
    except ValueError as e:
        if type(e) is ValueError:
            raise
        raise ValueError("请使用 .xlsx 或 UTF-8 CSV") from e
    except Exception as e:
        raise ValueError("无法解析表格，请使用模板填写") from e


def execute(recipe, result, fps, track=None):
    im, cols, rows, count = result
    if "slice" in recipe["steps"]:
        track = None
        cols, rows = recipe["cols"], recipe["rows"]
        if im.width % cols or im.height % rows:
            raise ValueError("切图行列须能整除原图")
        count = cols * rows
    media.grid({"cols": cols, "rows": rows, "count": count}, im)
    frames = list(media.slices(im, cols, rows, count))
    for step in recipe["steps"]:
        if step == "slice":
            continue
        if step == "align":
            w, h = max(f.width for f in frames), max(f.height for f in frames)
            media.check_size(w * cols, h * rows)
            aligned = []
            for f in frames:
                canvas = Image.new("RGBA", (w, h))
                f = f.crop(f.getbbox())
                canvas.paste(f, ((w - f.width) // 2, h - f.height))
                aligned.append(canvas)
            frames = aligned
        elif step == "trim":
            frames = [f.crop(f.getbbox()) for f in frames]
        else:
            scale = recipe["scale"] if step == "scale" else 100
            media.check_size(
                max(1, round(max(f.width for f in frames) * scale / 100)) * cols,
                max(1, round(max(f.height for f in frames) * scale / 100)) * rows,
            )
            frames = [
                media.process(
                    f, {"scale": scale, "cutout": step == "cutout", "tolerance": recipe["tolerance"]}
                )
                for f in frames
            ]
    packed, c, r, n = media.pack(frames, cols)
    data, mime = media.export(
        packed, {"op": recipe["output"], "cols": c, "rows": r, "count": n, "fps": fps, "timing": track}
    )
    return packed, data, mime
