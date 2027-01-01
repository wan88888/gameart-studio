"""FastAPI transport for the browser and authenticated integrations."""

import asyncio
import base64
import json
import os
import re
import shutil
import tempfile
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import access
import assembly
import atelier
import delivery
import forge
import idle
import jobs as orders
import media
import playmix
import production
import providers
import server
import storage
import timing
import uvicorn
import world
from contracts import JobStatus, LoginResponse, SaveAsset, Submission
from database import (
    assets,
    deliveries,
    jobs,
    mix_keys,
    presets,
    projects,
    reviews,
    sessions,
    updates,
    users,
)
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

import motion

TOOLS = threading.BoundedSemaphore(2)
cookie = "studio_session"
bearer = HTTPBearer(auto_error=False)
ROLE = Literal["admin", "editor", "viewer"]


@asynccontextmanager
async def lifespan(app):
    if app.state.run_worker:
        server.setup()
        stop = threading.Event()
        thread = threading.Thread(target=server.work, args=(stop,), daemon=True)
        thread.start()
        if playmix.callback():
            threading.Thread(target=playmix.serve, args=(server.db, server.DATA, stop), daemon=True).start()
        server.READY.set()
    try:
        yield
    finally:
        if app.state.run_worker:
            stop.set()
            server.READY.set()
            thread.join(1)


app = FastAPI(
    title="GameArt Studio",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    description="团队模式先通过 /api/login 登录，后续使用浏览器会话或 Bearer 令牌。项目 ID 通过 project 参数传递，默认 default。",
)
app.state.run_worker = True


@app.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="GameArt Studio · 开放 API",
        swagger_js_url="/api-docs/swagger-ui-bundle.js",
        swagger_css_url="/api-docs/swagger-ui.css",
        swagger_favicon_url="/fox.svg",
        swagger_ui_parameters={"validatorUrl": None},
    )


def allowed(headers):
    host = headers.get("host", "")
    origin = headers.get("origin")
    hosts = {f"127.0.0.1:{server.PORT}", f"localhost:{server.PORT}"}
    if access.team():
        hosts.update(os.getenv("STUDIO_HOSTS", "").split(","))
    return bool(
        host
        and host in hosts
        and (not origin or origin in ("http://" + host, "https://" + host))
        and headers.get("sec-fetch-site") != "cross-site"
    )


def error(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


@app.middleware("http")
async def guard(request: Request, call_next):
    if not allowed(request.headers):
        return error("不允许的访问来源", 403)
    if request.method == "POST":
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return error("请提交 JSON 数据", 415)
        length = request.headers.get("content-length", "")
        if (
            not length.isdigit()
            or not 0 < int(length) <= 48 * 1024 * 1024
            or "transfer-encoding" in request.headers
        ):
            return error("上传总大小请控制在 35 MB 以内", 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.path == "/docs":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
        )
    else:
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        )
    return response


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return error(exc.detail, exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return error("请求参数不正确，请检查 " + str(exc.errors()[0]["loc"][-1]))


@app.exception_handler(IntegrityError)
async def conflict(request, exc):
    return error("数据冲突，请刷新后重试", 409)


@app.exception_handler(ValueError)
@app.exception_handler(KeyError)
@app.exception_handler(TypeError)
async def invalid(request, exc):
    return error(str(exc)[:300] if isinstance(exc, ValueError) else "参数缺失或类型不正确")


def actor(request: Request, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if auth and not access.team():
        raise HTTPException(401, "本机工作区不接受访问令牌")
    token = auth.credentials if auth else request.cookies.get(cookie, "")
    request.state.token = token
    with server.db() as conn:
        return access.identify(conn, token)


User = Annotated[dict, Depends(actor)]


def scope(user: User, project: str = Query(default="default", max_length=40)):
    with server.db() as conn:
        if not conn.scalar(select(projects.c.id).where(projects.c.id == project)):
            raise HTTPException(404, "项目不存在")
    return project


Project = Annotated[str, Depends(scope)]


def writer(user: User):
    access.require(user, ("admin", "editor"))
    return user


def admin(user: User):
    access.require(user, ("admin",))
    return user


class Credentials(BaseModel):
    name: str = Field(max_length=40)
    password: str = Field(max_length=256)


class Account(Credentials):
    role: ROLE


class Role(BaseModel):
    role: ROLE


@app.get("/api/health")
def health():
    return {"status": "ok", "team": access.team()}


@app.post("/api/login", response_model=LoginResponse)
def login(body: Credentials, response: Response, request: Request):
    if not access.team():
        raise HTTPException(400, "本机模式无需登录")
    with server.db() as conn:
        token = access.login(conn, body.name, body.password)
    response.set_cookie(
        cookie,
        token,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        max_age=access.TTL,
        path="/api",
    )
    return {"access_token": token, "token_type": "bearer", "expires_in": access.TTL}


@app.get("/api/me")
def me(user: User):
    return user


@app.post("/api/logout")
def logout(request: Request, response: Response, user: User):
    with server.db(True) as conn:
        conn.execute(sessions.delete().where(sessions.c.id == access.digest(request.state.token)))
    response.delete_cookie(cookie, path="/api")
    return {}


@app.get("/api/users")
def people(user: Annotated[dict, Depends(admin)]):
    with server.db() as conn:
        return (
            conn.execute(select(users.c.id, users.c.name, users.c.role).order_by(users.c.name))
            .mappings()
            .all()
        )


@app.post("/api/users")
def create_user(body: Account, user: Annotated[dict, Depends(admin)]):
    if not access.team():
        raise HTTPException(400, "请先启用团队模式")
    with server.db(True) as conn:
        return access.create(conn, body.name, body.password, body.role)


@app.post("/api/users/{uid}")
def change_role(uid: str, body: Role, user: Annotated[dict, Depends(admin)]):
    if uid == user["id"]:
        raise HTTPException(400, "不能修改自己的权限")
    with server.db(True) as conn:
        if not conn.execute(users.update().where(users.c.id == uid).values(role=body.role)).rowcount:
            raise HTTPException(404, "用户不存在")
        conn.execute(sessions.delete().where(sessions.c.user_id == uid))
    return {}


def job_info(row):
    spec = json.loads(row["spec"])
    return {
        **{
            k: row[k]
            for k in (
                "id",
                "name",
                "kind",
                "status",
                "asset",
                "error",
                "created",
                "batch",
                "parent",
                "stage",
                "qc",
                "cancel_requested",
            )
        },
        "timeline": json.loads(row["timeline"] or "[]"),
        "split": spec.get("split", 0),
        "tool": spec.get("recipe", {}).get("tool", ""),
        "verdict": json.loads(row["review"] or "{}").get("verdict"),
        "packaged": int(bool(row["product"])),
        "model": providers.active(spec),
        "paid": bool(providers.paid(spec)),
        "brief": spec.get("production", {}).get("brief", spec.get("prompt", "")),
        "style": spec.get("style", ""),
        "size": spec.get("size", ""),
        "templates": {
            k: v["id"]
            for k, v in spec.get("production", {}).items()
            if k in ("profile", "style", "prompt", "flow")
        },
        **{k: spec.get(k, "") for k in ("view", "mode", "action", "cells")},
    }


@app.get("/api/state")
def state(project: Project):
    with server.db() as conn:
        all_assets = (
            conn.execute(
                select(assets)
                .where(assets.c.project == project)
                .order_by(assets.c.created.desc(), assets.c.version.desc())
            )
            .mappings()
            .all()
        )
        tasks = conn.execute(
            select(jobs)
            .where(jobs.c.project == project)
            .order_by(jobs.c.created.desc(), jobs.c.position.desc())
        ).mappings()
        review_log = {}
        for uid, body in conn.execute(
            select(reviews.c.asset, reviews.c.body)
            .where(reviews.c.project == project)
            .order_by(reviews.c.seq)
        ):
            review_log.setdefault(uid, []).append(json.loads(body))
        return {
            "presets": production.catalog(conn, project),
            "feedback": review_log,
            "members": list(conn.scalars(select(users.c.name).where(users.c.role != "viewer")))
            if access.team()
            else ["本机工作区"],
            "assets": [a for a in all_assets if not a["trashed"]],
            "trash": [a for a in all_assets if a["trashed"]],
            "jobs": [job_info(j) for j in tasks],
            "projects": conn.execute(select(projects).order_by(projects.c.name)).mappings().all(),
            "queue": "Celery" if server.distributed() else "local",
        }


@app.get("/api/models")
def models(user: User):
    ready = server.logged_in()
    with server.db() as conn:
        entries = providers.catalog(conn, user["role"])
        defaults = orders.preferences(conn)
        catalog = forge.model_catalog(ready, entries)
        for kind, key in (("image", "imageModel"), ("video", "videoModel")):
            value = defaults.get(key, orders.PREFERENCES[key])
            if value != forge.MOTION_MODE and not any(
                m["id"] == value and m["kind"] == kind for m in catalog
            ):
                catalog.append(
                    {
                        "id": value,
                        "kind": kind,
                        "label": value,
                        "provider": "历史配置",
                        "enabled": False,
                        "reason": "不可用",
                        "notice": "模型已下架，请重新选择",
                    }
                )
        return {
            "codex": ready,
            "clip": bool(shutil.which("ffmpeg")),
            "models": catalog,
            "providers": list(entries.values()),
            "defaults": defaults,
        }


class ProviderConfig(BaseModel):
    key: str = Field(default="", max_length=2048, json_schema_extra={"writeOnly": True})
    remaining: int = Field(default=10, ge=0, le=100000)
    editors: bool = False
    remove: bool = False


@app.post("/api/providers/{name}", dependencies=[Depends(admin)])
def provider_config(name: str, body: ProviderConfig):
    with server.db(True) as conn:
        providers.configure(conn, server.DATA, name, body.model_dump())
        return providers.catalog(conn, "admin")[name]


@app.get("/api/video/{uid}", response_class=FileResponse)
def source_video(uid: str, project: Project):
    row = get_job(project, uid)
    if not row["product"] or json.loads(row["spec"])["mode"] != "i2v":
        raise HTTPException(404, "当前任务无生成视频")
    clip = storage.cached(server.DATA, server.DATA / row["product"] / "source.mp4")
    if not clip.is_file():
        raise HTTPException(404, "未找到生成视频")
    return FileResponse(clip, media_type="video/mp4")


def get_job(project, uid):
    with server.db() as conn:
        row = (
            conn.execute(select(jobs).where(jobs.c.id == uid, jobs.c.project == project)).mappings().first()
        )
        if not row:
            raise HTTPException(404, "任务不存在")
        return row


@app.get("/api/jobs/{uid}", response_model=JobStatus)
def job_status(uid: str, project: Project):
    return job_info(get_job(project, uid))


@app.post("/api/jobs/{uid}/unpack", dependencies=[Depends(writer)])
def unpack(uid: str, project: Project):
    """把已完成套图中的有效单件保存为可独立审核的素材。"""
    with server.db(True) as conn:
        row = (
            conn.execute(
                select(jobs)
                .where(jobs.c.id == uid, jobs.c.project == project, jobs.c.status == "done")
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if not row or not row["product"]:
            raise HTTPException(404, "未找到成品")
        production.asset_row(conn, project, row["asset"], lock=True)
        spec = json.loads(row["spec"])
        tool = spec.get("recipe", {}).get("tool")
        folder = server.DATA / row["product"]
        if tool == "props":
            folder = folder / "props"
            names = forge.load(storage.cached(server.DATA, folder / "names.json"))
            parts = [
                (key, names[key])
                for key in (
                    box["id"]
                    for box in forge.load(storage.cached(server.DATA, folder / "boxes.json"))["items"]
                )
                if re.fullmatch(r"prop[0-9]{2}", key)
            ]
        elif tool == "styles":
            parts = [
                (f"style{i + 1}", f"{row['name']} · {i + 1} {title}")
                for i, title in enumerate(spec["recipe"]["styles"])
            ]
        elif tool == "side":
            parts = [("front", "正视底图"), ("depth", "深度图")]
            if spec["recipe"]["shines"].strip():
                parts.append(("light", "发光图"))
        else:
            raise ValueError("该任务没有可拆出的单件")
        ids = []
        for key, name in parts:
            source = f"part:{uid}:{key}"
            saved = conn.scalar(
                select(assets.c.id).where(
                    assets.c.project == project, assets.c.source == source, assets.c.trashed == 0
                )
            )
            if not saved:
                saved = server.insert(
                    conn,
                    name,
                    row["kind"],
                    atelier.single(storage.cached(server.DATA, folder / (key + ".png"))),
                    source=source,
                    author=spec.get("author", ""),
                    origin=row["asset"],
                    project=project,
                    prompt=spec["prompt"],
                )
            ids.append(saved)
        return {"ids": ids}


@app.get("/api/workflow/{uid}")
def workflow(uid: str, project: Project):
    row = get_job(project, uid)
    if row["product"]:
        path = storage.cached(server.DATA, server.DATA / row["product"] / "workflow.json")
        if path.is_file():
            return {**forge.load(path), "review": json.loads(row["review"] or "null")}
    return None


@app.get("/api/preview/{uid}", response_class=HTMLResponse)
def preview(uid: str, project: Project):
    row = get_job(project, uid)
    if row["product"] and (
        row["kind"] == "scene"
        or json.loads(row["spec"]).get("recipe", {}).get("tool") in ("directions", "turn")
    ):
        page = storage.cached(server.DATA, server.DATA / row["product"] / "preview/preview.html")
        if page.is_file():
            return HTMLResponse(
                page.read_bytes(),
                headers={
                    "Content-Security-Policy": "sandbox allow-scripts; default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'self'"
                },
            )
    raise HTTPException(404, "未找到试玩文件")


@app.get("/api/file/{name}", response_class=FileResponse)
def file(name: str, project: Project):
    with server.db() as conn:
        if not re.fullmatch(r"[0-9a-f]{32}\.(png|webp)", name) or not conn.scalar(
            select(assets.c.id).where(assets.c.id == name[:32], assets.c.project == project)
        ):
            raise HTTPException(404, "素材不存在")
    path = storage.cached(server.DATA, server.DATA / name)
    if not path.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(path)


def archive(project, uid, group):
    if not re.fullmatch("[0-9a-f]{32}", uid):
        raise HTTPException(404, "资源不存在")
    stream = tempfile.TemporaryFile()  # noqa: SIM115 - the response iterator closes it
    try:
        with server.db() as conn:
            orders.archive(conn, server.DATA, uid, group, stream, project)
        stream.seek(0)
    except Exception:
        stream.close()
        raise

    def chunks():
        with stream:
            while chunk := stream.read(256 * 1024):
                yield chunk

    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="forge-{uid[:8]}.zip"'},
    )


@app.get("/api/bundle/{uid}", response_class=StreamingResponse)
def bundle(uid: str, project: Project):
    return archive(project, uid, False)


@app.get("/api/collection/{uid}", response_class=StreamingResponse)
def collection(uid: str, project: Project):
    return archive(project, uid, True)


class OmniOptions(BaseModel):
    seconds: int = Field(4, ge=3, le=15, strict=True)
    resolution: Literal["720p", "1080p"] = "720p"
    pin: bool = Field(False, strict=True)


class Item(BaseModel):
    replay: str = ""
    recipe: atelier.Recipe | None = None
    styleId: str = ""
    profileId: str = ""
    promptId: str = ""
    flowId: str = ""
    link: str = Field("", max_length=48)
    revisionOf: str = ""
    kind: Literal["character", "animation", "effect", "scene", "ui", "item"]
    size: Literal["1024x1024", "1536x1024", "1024x1536"]
    name: str = ""
    prompt: str = ""
    view: str = ""
    style: str = ""
    mode: str | None = None
    fps: int | None = None
    action: str = ""
    imageModel: str | None = None
    videoModel: str | None = None
    omni: OmniOptions | None = None
    keyMode: str | None = None
    playback: Literal["auto", "cycle", "oneshot", "pingpong"] = "auto"
    findCycle: bool = False
    cells: str | None = None
    split: Literal[0, 2, 4] = 0
    intensity: int | None = None
    color: str | None = None


class Generate(BaseModel):
    requestId: str = Field("", max_length=100)
    items: list[Item] = Field(min_length=1, max_length=100)
    reference: str = Field("", description="可选参考图，使用 Base64 data URL")
    referenceId: str = ""
    video: str = Field("", description="本地视频任务的 Base64 data URL")
    batch: bool = False
    paidModels: list[str] = Field(
        default_factory=list,
        max_length=100,
        description="每个付费任务均需明确写入所选 provider/model，重复任务重复填写",
    )


class Ticket(BaseModel):
    id: str
    paidModels: list[str] = Field(default_factory=list, max_length=1)


class Family(BaseModel):
    family: str


class Review(Ticket):
    verdict: Literal["pending", "accepted", "revise"]
    note: str = ""


class ProjectName(BaseModel):
    name: str


class Settings(BaseModel):
    imageModel: str
    videoModel: str
    effects: str
    fps: int


def change(op, data, project, actor=None):
    with server.db(True) as conn:
        result = server.change(conn, op, data, project, actor)
    if "ids" in result:
        server.READY.set()
    return result


@app.post("/api/generate", dependencies=[Depends(writer)], response_model=Submission)
def generate(body: Generate, project: Project, user: User):
    """提交 1 至 100 个素材任务。用返回的 ids 查询进度，整套资源使用 batch 下载。"""
    return change("generate", body.model_dump(exclude_none=True), project, user)


@app.post("/api/projects", dependencies=[Depends(writer)])
def create_project(body: ProjectName, project: Project):
    return change("projects", body.model_dump(), project)


@app.post("/api/preferences", dependencies=[Depends(admin)])
def preferences(body: Settings, project: Project):
    return change("preferences", body.model_dump(), project)


@app.post("/api/save", dependencies=[Depends(writer)])
def save(body: SaveAsset, project: Project, user: User):
    return change("save", body.model_dump(exclude_none=True), project, user)


@app.post("/api/review", dependencies=[Depends(writer)])
def review(body: Review, project: Project, user: User):
    return change("review", body.model_dump(), project, user)


@app.post("/api/cancel", dependencies=[Depends(writer)])
@app.post("/api/retry", dependencies=[Depends(writer)])
def task(request: Request, body: Ticket, project: Project, user: User):
    return change(request.url.path.split("/")[-1], body.model_dump(), project, user)


@app.post("/api/star", dependencies=[Depends(writer)])
@app.post("/api/trash", dependencies=[Depends(writer)])
@app.post("/api/restore", dependencies=[Depends(writer)])
def family(request: Request, body: Family, project: Project):
    return change(request.url.path.split("/")[-1], body.model_dump(), project)


class EffectSample(BaseModel):
    view: Literal["爆炸特效", "消除特效", "奖励特效", "魔法特效"]
    prompt: str = Field("", max_length=1200)
    color: str = Field(pattern=r"^#[a-fA-F0-9]{6}$")
    intensity: int = Field(ge=4, le=40)


@app.post("/api/effect-preview")
def effect_preview(body: EffectSample, user: User):
    with TOOLS:
        frames = motion.preview_fx(body.model_dump())
        image, cols, rows, count = media.pack(frames, 4)
        return {"source": server.as_url(media.png(image)), "cols": cols, "rows": rows, "count": count}


class ChunkPreview(BaseModel):
    cells: str = Field(max_length=576)
    size: Literal["768x512", "1024x1024", "1536x1024", "1024x1536"]
    split: Literal[2, 4]


@app.post("/api/check-rooms")
def check_rooms(body: ChunkPreview, user: User):
    with TOOLS, tempfile.TemporaryDirectory() as tmp:
        w, _, grid = world.layout(body.size, body.cells.replace("x", "b").replace(".", "g"))
        root = Path(tmp)
        report = world.chunks(grid, w, 40 if w == 12 else 64, body.split, root)
        image = root / "rooms/quality/chunk-debug.png"
        return {
            "image": server.as_url(image.read_bytes()),
            **{k: report[k] for k in ("status", "placed", "problems", "warnings")},
        }


class PartPreview(BaseModel):
    source: str
    recipe: atelier.Recipe


@app.post("/api/idle-parts")
def preview_parts(body: PartPreview, user: User):
    if body.recipe.tool != "idle":
        raise ValueError("请选择动态待机")
    with TOOLS, tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        media.read(media.decode(body.source)).save(root / "reference.png")
        w = atelier.Workshop({"recipe": body.recipe.model_dump(), "fps": 10}, root, root, lambda *_: None)
        idle.prepare(w, atelier.run)
        return {"image": server.as_url((root / "parts/parts.png").read_bytes())}


@app.post("/api/tool")
def tool(body: dict, user: User):
    with TOOLS:
        im, cols, rows, count = media.tool(body)
        return {"source": server.as_url(media.png(im)), "cols": cols, "rows": rows, "count": count}


@app.get("/api/idle-preview/{uid}", response_class=FileResponse)
def idle_preview(uid: str, project: Project):
    job = get_job(project, uid)
    if not job["product"] or json.loads(job["spec"]).get("recipe", {}).get("tool") != "idle":
        raise HTTPException(404, "待机预览不存在")
    with server.db() as conn:
        production.asset_row(conn, project, job["asset"])
    return FileResponse(
        storage.cached(server.DATA, server.DATA / job["product"] / "motion/look.webp"),
        media_type="image/webp",
    )


@app.get("/api/assets/{uid}/gif", response_class=Response)
def asset_gif(uid: str, project: Project):
    with server.db() as conn:
        asset = production.asset_row(conn, project, uid)
    with TOOLS:
        image = media.read(storage.cached(server.DATA, server.DATA / (uid + ".png")).read_bytes())
        data, mime = media.export(image, {**asset, "op": "gif"})
        return Response(data, media_type=mime)


@app.get("/api/assets/{uid}/motion")
def motion_report(uid: str, project: Project):
    with server.db() as conn:
        a = production.asset_row(conn, project, uid)
    if a["count"] < 2:
        raise ValueError("请先选择多帧素材")
    with TOOLS:
        image = media.read(storage.cached(server.DATA, server.DATA / (uid + ".png")).read_bytes())
        frames = media.slices(image, a["cols"], a["rows"], a["count"])
        track = timing.normalize(a["timing"], a["count"], a["fps"])
        order = timing.sequence(track)
        facts, heat = timing.measure(
            [frames[i] for i in order], {"durationsMs": [track["durationsMs"][i] for i in order]}
        )
        return {"facts": facts, "image": server.as_url(heat)}


@app.post("/api/export", response_class=Response)
def export(body: dict, user: User):
    with TOOLS:
        data, mime = media.export(media.read(media.decode(body["source"])), body)
        return Response(data, media_type=mime)


def revision(token):
    with server.db() as conn:
        access.identify(conn, token)
        return conn.scalar(select(updates.c.revision))


@app.websocket("/api/events")
async def events(socket: WebSocket):
    if not allowed(socket.headers):
        await socket.close(code=4403)
        return
    token = socket.cookies.get(cookie, "")
    await socket.accept()
    last = None
    try:
        while True:
            value = await run_in_threadpool(revision, token)
            if value != last:
                await socket.send_json({"revision": value})
                last = value
            try:
                await asyncio.wait_for(socket.receive_text(), timeout=1)
            except TimeoutError:
                pass
    except HTTPException:
        await socket.close(code=4401)
    except (WebSocketDisconnect, OSError):
        return


class EntryAction(BaseModel):
    action: Literal["star", "delete"]
    version: int


@app.post("/api/presets", dependencies=[Depends(writer)])
def save_preset(body: production.Recipe, project: Project):
    with server.db(True) as conn:
        return production.save(conn, project, body)


@app.post("/api/presets/{uid}", dependencies=[Depends(writer)])
def change_preset(uid: str, body: EntryAction, project: Project):
    with server.db(True) as conn:
        query = (
            presets.delete()
            if body.action == "delete"
            else presets.update().values(star=1 - presets.c.star)
        )
        if not conn.execute(
            query.where(
                presets.c.id == uid, presets.c.version == body.version, presets.c.project == project
            )
        ).rowcount:
            raise ValueError("模板已更新，请刷新")
        return {}


class Mark(BaseModel):
    frame: int = Field(ge=1, le=256)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Feedback(BaseModel):
    mark: Mark | None = None
    action: Literal["submit", "accepted", "revise", "comment", "pending"]
    note: str = Field("", max_length=400)
    assignee: str = ""


@app.post("/api/feedback/{uid}", dependencies=[Depends(writer)])
def feedback(uid: str, body: Feedback, project: Project, user: User):
    with server.db(True) as conn:
        return production.review(
            conn,
            project,
            uid,
            body.action,
            body.note,
            body.assignee,
            user,
            body.mark.model_dump() if body.mark else None,
        )


@app.get("/api/batch-template")
def sheet_template(user: User):
    return Response(
        assembly.template(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="GameArt-batch.xlsx"'},
    )


class Spreadsheet(BaseModel):
    source: str = Field(max_length=2800000)


@app.post("/api/spreadsheet", dependencies=[Depends(writer)])
def spreadsheet(body: Spreadsheet, project: Project):
    with TOOLS, server.db() as conn:
        return assembly.parse(conn, project, media.decode(body.source))


class RunFlow(BaseModel):
    flow: str
    asset: str


@app.post("/api/run-flow")
def flow_export(body: RunFlow, project: Project):
    with TOOLS, server.db() as conn:
        a = production.asset_row(conn, project, body.asset)
        flow = next(
            (p for p in production.catalog(conn, project) if p["id"] == body.flow and p["kind"] == "flow"),
            None,
        )
        if not flow:
            raise ValueError("请选择有效的工作流")
        image = media.read(storage.cached(server.DATA, server.DATA / (a["id"] + ".png")).read_bytes())
        _, data, mime = assembly.execute(
            flow, (image, a["cols"], a["rows"], a["count"]), a["fps"], a["timing"]
        )
        return Response(data, media_type=mime)


class Switch(BaseModel):
    enable: bool


@app.post("/api/integrations/playmix", dependencies=[Depends(admin)])
def mix_config(body: Switch, project: Project):
    with server.db(True) as conn:
        return playmix.rotate(conn, server.DATA, project, body.enable)


@app.get("/api/integrations/playmix", dependencies=[Depends(admin)])
def mix_status(project: Project):
    with server.db() as conn:
        return {
            "project": project,
            "enabled": bool(conn.scalar(select(mix_keys.c.id).where(mix_keys.c.id == project))),
            "callback": bool(playmix.callback()),
            "events": [
                {**json.loads(r.body), "status": r.status, "attempts": r.attempts}
                for r in conn.execute(
                    select(deliveries)
                    .where(deliveries.c.project == project)
                    .order_by(deliveries.c.created.desc())
                    .limit(20)
                )
            ],
        }


@app.get("/api/playmix/{project}/manifest")
def mix_manifest(project: str, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    with server.db() as conn:
        playmix.authorize(conn, project, auth)
        return playmix.manifest(conn, server.DATA, project)


@app.get("/api/playmix/{project}/files/{uid}.png", response_class=FileResponse)
def mix_image(
    project: str, uid: str, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
):
    with server.db() as conn:
        playmix.authorize(conn, project, auth)
        if uid not in playmix.released(conn, project):
            raise HTTPException(404, "版本未发布")
        return FileResponse(
            storage.cached(server.DATA, server.DATA / (uid + ".png")), media_type="image/png"
        )


@app.get("/api/playmix/{project}/directions/{uid}/{name}", response_class=FileResponse)
def mix_direction(
    project: str, uid: str, name: str, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
):
    with server.db() as conn:
        playmix.authorize(conn, project, auth)
        if name not in playmix.DIRECTION_FILES or uid not in playmix.released(conn, project):
            raise HTTPException(404, "版本未发布")
        folder = playmix.direction_folder(conn, server.DATA, project, uid)
        if not folder:
            raise HTTPException(404, "该素材没有八方向动画")
        return FileResponse(storage.cached(server.DATA, folder / name))


@app.get("/api/samples/{name}", response_class=Response)
def sample_frames(name: Literal["scout", "bottle", "chest", "tower"], user: User):
    from PIL import Image, ImageSequence

    with Image.open(server.ROOT / "studio/public/art/forge" / (name + ".webp")) as src:
        sheet = Image.new("RGBA", (src.width * src.n_frames, src.height))
        for i, frame in enumerate(ImageSequence.Iterator(src)):
            sheet.paste(frame, (i * src.width, 0))
    return Response(media.png(sheet), media_type="image/png")


class Selection(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


class Organize(Selection):
    op: Literal["move", "tags", "star", "unstar", "trash", "delivery", "remove"]
    folder: str = Field("", max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=20)


@app.post("/api/library", dependencies=[Depends(writer)])
def organize(body: Organize, project: Project):
    with server.db(True) as conn:
        selected = [production.asset_row(conn, project, uid, True) for uid in sorted(set(body.ids))]
        if body.op in ("delivery", "remove"):
            for row in selected:
                if body.op == "delivery":
                    events = production.history(conn, project, row["id"])
                    if not events or events[-1]["verdict"] != "accepted":
                        raise ValueError("仅可将已确认采用的版本加入交付清单")
                conn.execute(
                    assets.update()
                    .where(assets.c.id == row["id"])
                    .values(delivery=int(body.op == "delivery"))
                )
            return {"count": len(selected)}
        families = {row["family"] for row in selected}
        if body.op == "trash":
            for family in sorted(families):
                server.change(conn, "trash", {"family": family}, project)
        else:
            if body.op == "tags":
                tags = list(dict.fromkeys(v.strip() for v in body.tags if v.strip()))
                if any(len(v) > 24 or "," in v for v in tags):
                    raise ValueError("每个标签最多 24 字，不能包含逗号")
                update = {"tags": ",".join(tags)}
            elif body.op == "move":
                update = {"folder": body.folder.strip()}
            else:
                update = {"star": int(body.op == "star")}
            conn.execute(
                assets.update()
                .where(assets.c.family.in_(families), assets.c.project == project)
                .values(**update)
            )
    return {"count": len(families)}


@app.post("/api/assets/{uid}/restore-version", dependencies=[Depends(writer)])
def restore_version(uid: str, project: Project, user: User):
    with server.db(True) as conn:
        a = production.asset_row(conn, project, uid, True)
        im = media.read(storage.cached(server.DATA, server.DATA / (uid + ".png")).read_bytes())
        fresh = server.insert(
            conn,
            a["name"],
            a["kind"],
            (im, a["cols"], a["rows"], a["count"]),
            parent=a["family"],
            prompt=a["prompt"],
            source="restore",
            fps=a["fps"],
            track=a["timing"],
            project=project,
            author=user["name"],
            origin=uid,
        )
    return {"id": fresh}


class Dot(Mark):
    radius: int = Field(ge=0, le=32)
    color: str = Field(pattern=r"^(erase|#[a-fA-F0-9]{6})$")


class Repair(BaseModel):
    dots: list[Dot] = Field(min_length=1, max_length=512)


@app.post("/api/assets/{uid}/repair", dependencies=[Depends(writer)])
def repair_frame(uid: str, body: Repair, project: Project, user: User):
    from PIL import ImageDraw

    with server.db(True) as conn:
        a = production.asset_row(conn, project, uid, True)
        image = media.read(storage.cached(server.DATA, server.DATA / (uid + ".png")).read_bytes())
        w, h = a["width"] // a["cols"], a["height"] // a["rows"]
        for dot in body.dots:
            if dot.frame > a["count"]:
                raise ValueError("帧号超出素材范围")
            x = min(w - 1, int(w * dot.x))
            y = min(h - 1, int(h * dot.y))
            r = dot.radius
            l = ((dot.frame - 1) % a["cols"]) * w
            t = ((dot.frame - 1) // a["cols"]) * h
            area = image.crop((l + x - r, t + y - r, l + x + r + 1, t + y + r + 1))
            ink = (0, 0, 0, 0) if dot.color == "erase" else dot.color
            ImageDraw.Draw(area).ellipse((0, 0, 2 * r, 2 * r), fill=ink)
            if not r:
                ImageDraw.Draw(area).point((0, 0), fill=ink)
            left, top = max(0, x - r), max(0, y - r)
            patch = area.crop(
                (left - x + r, top - y + r, min(w, x + r + 1) - x + r, min(h, y + r + 1) - y + r)
            )
            image.paste(patch, (l + left, t + top))
        fresh = server.insert(
            conn,
            a["name"],
            a["kind"],
            (image, a["cols"], a["rows"], a["count"]),
            parent=a["family"],
            prompt=a["prompt"],
            source="repair",
            fps=a["fps"],
            track=a["timing"],
            project=project,
            author=user["name"],
            origin=uid,
        )
    return {"id": fresh}


class Delivery(Selection):
    preset: Literal["preview", "art", "cocos", "unity", "godot", "playmix", "generic"]


@app.post("/api/delivery", response_class=StreamingResponse)
def deliver(body: Delivery, project: Project):
    stream = tempfile.TemporaryFile()
    try:
        with TOOLS, server.db() as conn:
            delivery.selection(conn, server.DATA, project, body.ids, body.preset, stream)
        stream.seek(0)
    except Exception:
        stream.close()
        raise

    def chunks():
        with stream:
            while chunk := stream.read(262144):
                yield chunk

    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="gameart-{body.preset}.zip"'},
    )


@app.get("/api/jobs/{uid}/step/{token}", response_class=FileResponse)
def intermediate(uid: str, token: str, project: Project):
    row = get_job(project, uid)
    if not re.fullmatch("[a-f0-9]{64}", token) or not any(
        t.get("preview") == token for t in json.loads(row["timeline"] or "[]")
    ):
        raise HTTPException(404, "没有这张过程图")
    return FileResponse(storage.cached(server.DATA, server.DATA / uid / "checkpoints" / (token + ".png")))


@app.get("/api/jobs/{uid}/settings", dependencies=[Depends(writer)])
def settings_for_edit(uid: str, project: Project):
    row = get_job(project, uid)
    spec = json.loads(row["spec"])
    if row["status"] == "done":
        with server.db() as conn:
            production.asset_row(conn, project, row["asset"])
    info = job_info(row)
    fields = {
        k: spec[k]
        for k in ("fps", "split", "playback", "color", "intensity", "imageModel", "videoModel", "keyMode", "omni")
        if k in spec
    }
    fields["cycle"] = spec.get("findCycle", False)
    if spec["mode"] == "video":
        raw = storage.cached(server.DATA, server.DATA / uid / "input").read_bytes()
        fields.update(
            video="data:application/octet-stream;base64," + base64.b64encode(raw).decode(),
            fileName="原任务视频",
        )
    elif spec.get("hasReference") or row["parent"]:
        key = row["parent"] and get_job(project, row["parent"])["asset"]
        if spec.get("hasReference") or key:
            path = server.DATA / (key + ".png") if key else server.DATA / uid / "reference.png"
            fields["reference"] = server.as_url(storage.cached(server.DATA, path).read_bytes())
            fields["referenceId"] = key or spec.get("origin", "")
    if recipe := spec.get("recipe"):
        fields.update(
            {
                k: v
                for k, v in recipe.items()
                if k not in ("tool", "codex", "view", "source", "hand", "poses", "styles", "labels")
            }
        )
        fields.update(
            url=fields.pop("reference", ""),
            assetId=fields.pop("referenceId", ""),
            prior=recipe["source"],
            ai=recipe["codex"],
            view=recipe["view"],
            hands=bool(recipe["hand"]),
            box=recipe["hand"] or [],
            keys="\n".join(recipe["poses"]),
            styles="\n".join(recipe["styles"]),
            labels="\n".join(recipe["labels"]),
        )
    snapshots = [spec["production"][k] for k in info["templates"]]
    return {
        "fields": fields,
        "snapshots": snapshots,
        "templates": info["templates"],
        "mode": info["tool"] or info["mode"],
        "prompt": info["brief"],
        "view": info["view"],
        "size": info["size"],
        "style": info["style"],
        "action": info["action"],
        "cells": info["cells"],
        "name": info["name"],
        "replay": uid,
    }


class RetryList(Selection):
    paidModels: list[str] = Field(default_factory=list, max_length=100)


@app.post("/api/retry-many", dependencies=[Depends(writer)])
def retry_many(body: RetryList, project: Project, user: User):
    ids = list(dict.fromkeys(body.ids))
    with server.db(True) as conn:
        rows = (
            conn.execute(
                select(jobs)
                .where(jobs.c.project == project, jobs.c.id.in_(ids), jobs.c.status == "failed")
                .order_by(jobs.c.position)
                .with_for_update()
            )
            .mappings()
            .all()
        )
        if len(rows) != len(ids):
            raise ValueError("部分任务状态已变，请刷新后再试")
        specs = [json.loads(row["spec"]) for row in rows]
        providers.authorize(conn, specs, body.paidModels, user)
        for row, spec in zip(rows, specs, strict=True):
            model = providers.paid(spec)
            if row["stage"] == "blocked" and row["parent"] in ids and not model:
                continue
            orders.retry(conn, row["id"], project, user, [model] if model else [])
    server.READY.set()
    return {"ids": ids}


app.mount("/", StaticFiles(directory=server.WEB, html=True, check_dir=False), name="studio")


def serve():
    host = os.getenv("STUDIO_BIND", "127.0.0.1")
    if host != "127.0.0.1" and not access.team():
        raise RuntimeError("非本机监听必须启用团队认证")
    if os.getenv("STUDIO_OPEN") == "1":
        threading.Timer(1, webbrowser.open, args=(f"http://127.0.0.1:{server.PORT}",)).start()
    uvicorn.run(app, host=host, port=server.PORT, proxy_headers=False)


if __name__ == "__main__":
    serve()
