"""FastAPI transport for the browser and authenticated integrations."""

import asyncio
import json
import os
import re
import shutil
import tempfile
import threading
import webbrowser
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import access
import forge
import jobs as orders
import media
import server
import storage
import uvicorn
from contracts import JobStatus, LoginResponse, SaveAsset, Submission
from database import assets, jobs, projects, sessions, updates, users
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
        "verdict": json.loads(row["review"] or "{}").get("verdict"),
        "packaged": int(bool(row["product"])),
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
        return {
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
        return {
            "codex": ready,
            "clip": bool(shutil.which("ffmpeg")),
            "models": forge.model_catalog(ready),
            "defaults": orders.preferences(conn),
        }


def get_job(project, uid):
    with server.db() as conn:
        row = conn.execute(select(jobs).where(jobs.c.id == uid, jobs.c.project == project)).mappings().first()
        if not row:
            raise HTTPException(404, "任务不存在")
        return row


@app.get("/api/jobs/{uid}", response_model=JobStatus)
def job_status(uid: str, project: Project):
    return job_info(get_job(project, uid))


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
    if row["kind"] == "scene" and row["product"]:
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


class Item(BaseModel):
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
    keyMode: str | None = None
    findCycle: bool = False
    cells: str | None = None
    intensity: int | None = None
    color: str | None = None


class Generate(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=12)
    reference: str = Field("", description="可选参考图，使用 Base64 data URL")
    referenceId: str = ""
    video: str = Field("", description="本地视频任务的 Base64 data URL")
    batch: bool = False


class Ticket(BaseModel):
    id: str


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


def change(op, data, project):
    with server.db(True) as conn:
        result = server.change(conn, op, data, project)
    if "ids" in result:
        server.READY.set()
    return result


@app.post("/api/generate", dependencies=[Depends(writer)], response_model=Submission)
def generate(body: Generate, project: Project):
    """提交 1 至 12 个素材任务。用返回的 ids 查询进度，整套资源使用 batch 下载。"""
    return change("generate", body.model_dump(exclude_none=True), project)


@app.post("/api/projects", dependencies=[Depends(writer)])
def create_project(body: ProjectName, project: Project):
    return change("projects", body.model_dump(), project)


@app.post("/api/preferences", dependencies=[Depends(admin)])
def preferences(body: Settings, project: Project):
    return change("preferences", body.model_dump(), project)


@app.post("/api/save", dependencies=[Depends(writer)])
def save(body: SaveAsset, project: Project):
    return change("save", body.model_dump(exclude_none=True), project)


@app.post("/api/review", dependencies=[Depends(writer)])
def review(body: Review, project: Project):
    return change("review", body.model_dump(), project)


@app.post("/api/cancel", dependencies=[Depends(writer)])
@app.post("/api/retry", dependencies=[Depends(writer)])
def task(request: Request, body: Ticket, project: Project):
    return change(request.url.path.split("/")[-1], body.model_dump(), project)


@app.post("/api/star", dependencies=[Depends(writer)])
@app.post("/api/trash", dependencies=[Depends(writer)])
@app.post("/api/restore", dependencies=[Depends(writer)])
def family(request: Request, body: Family, project: Project):
    return change(request.url.path.split("/")[-1], body.model_dump(), project)


@app.post("/api/tool")
def tool(body: dict, user: User):
    with TOOLS:
        im, cols, rows, count = media.tool(body)
        return {"source": server.as_url(media.png(im)), "cols": cols, "rows": rows, "count": count}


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
