"""Loopback-only web host and serial Forge job queue."""

import base64
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import forge
import jobs as orders
import media

ROOT = media.ROOT
WEB = ROOT / "studio/dist"
DATA = ROOT / "outputs" / "workbench"
PORT = int(os.environ.get("STUDIO_PORT", "8765"))
READY = threading.Event()
TOOLS = threading.BoundedSemaphore(2)


@contextmanager
def db():
    conn = sqlite3.connect(DATA / "studio.sqlite", timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def insert(conn, name, kind, result, parent=None, prompt="", source="import", fps=10):
    im, cols, rows, count = result
    uid = uuid.uuid4().hex
    group = parent or uid
    old = conn.execute(
        "SELECT * FROM assets WHERE family=? ORDER BY version DESC LIMIT 1", (group,)
    ).fetchone()
    if parent and not old:
        raise ValueError("原素材不存在")
    version = old["version"] + 1 if old else 1
    im.save(DATA / f"{uid}.png")
    thumb = im.copy()
    thumb.thumbnail((512, 420))
    thumb.save(DATA / f"{uid}.webp", quality=90)
    conn.execute(
        "INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            uid,
            group,
            version,
            name[:64],
            kind,
            im.width,
            im.height,
            cols,
            rows,
            count,
            fps,
            old["star"] if old else 0,
            source,
            prompt,
            int(time.time() * 1000),
        ),
    )
    return uid


def setup():
    DATA.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS assets(
              id TEXT PRIMARY KEY, family TEXT, version INTEGER, name TEXT, kind TEXT, width INTEGER,
              height INTEGER, cols INTEGER, rows INTEGER, count INTEGER, fps INTEGER, star INTEGER,
              source TEXT, prompt TEXT, created INTEGER, UNIQUE(family,version));
            CREATE TABLE IF NOT EXISTS jobs(
              id TEXT PRIMARY KEY, name TEXT, kind TEXT, spec TEXT, status TEXT, asset TEXT,
              error TEXT, created INTEGER);
        """)
        orders.schema(conn)
        conn.execute(
            "UPDATE jobs SET status='failed', error='服务重启，任务已中断，请检查结果后再重试。' WHERE status='running'"
        )
        if not conn.execute("SELECT 1 FROM assets LIMIT 1").fetchone():
            examples = [
                ("森林游侠", "character"),
                ("风车山谷", "scene"),
                ("生命药水", "item"),
                ("星环爆发", "effect"),
                ("冰晶幼龙", "character"),
                ("秘藏宝箱", "item"),
            ]
            sheet = media.read((ROOT / "src/v040/fox-new-sheet-4x.png").read_bytes())
            insert(conn, "小狐狸 · 动作序列", "animation", (sheet, 8, 1, 8), source="sample")
            jump = media.read((ROOT / "studio/public/art/jump.webp").read_bytes())
            insert(conn, "薄荷史莱姆 · 跳跃", "animation", (jump, 3, 2, 6), source="sample", fps=6)
            for i in reversed(range(len(examples))):
                im = media.read((ROOT / f"studio/public/art/sample-{i}.webp").read_bytes())
                insert(conn, *examples[i], (im, 1, 1, 1), source="sample")


def logged_in():
    try:
        result = subprocess.run(
            ["codex", "login", "status"], capture_output=True, text=True, timeout=6, check=False
        )
        return result.returncode == 0 and "chatgpt" in (result.stdout + result.stderr).lower()
    except (OSError, subprocess.TimeoutExpired):
        return False


def enqueue(conn, data):
    return orders.enqueue(conn, data, DATA, logged_in)


def process_next():
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
        if not job:
            READY.clear()
            return False
        uid = job["id"]
        if job["parent"]:
            parent = conn.execute("SELECT * FROM jobs WHERE id=?", (job["parent"],)).fetchone()
            if not parent or parent["status"] != "done":
                conn.execute(
                    "UPDATE jobs SET status='failed',stage='blocked',error='角色未完成，请先重试同批角色。' WHERE id=?",
                    (uid,),
                )
                return True
        conn.execute("UPDATE jobs SET status='running',stage='准备素材' WHERE id=?", (uid,))

    def stage(label):
        with db() as conn:
            conn.execute("UPDATE jobs SET stage=? WHERE id=?", (label, uid))

    try:
        if job["parent"]:
            shutil.copyfile(DATA / (parent["asset"] + ".png"), DATA / uid / "reference.png")
        spec = orders.normalize(json.loads(job["spec"]), orders.PREFERENCES)
        result, source, product = orders.produce(DATA, job, spec, stage, logged_in)
        with db() as conn:
            asset = insert(
                conn,
                job["name"],
                job["kind"],
                result,
                prompt=media.brief(spec),
                source=source,
                fps=spec["fps"],
            )
            conn.execute(
                "UPDATE jobs SET status='done',stage='',asset=?,product=? WHERE id=?", (asset, product, uid)
            )
    except Exception as exc:  # noqa: BLE001 - isolate failures at the job boundary
        traceback.print_exc()
        with db() as conn:
            conn.execute("UPDATE jobs SET status='failed',error=? WHERE id=?", (str(exc)[:500], uid))
    return True


def work():
    while True:
        READY.wait()
        process_next()


def change(conn, endpoint, data):
    if endpoint == "generate":
        return enqueue(conn, data)
    if endpoint == "save":
        im = media.read(media.decode(data["source"]))
        kind = data["kind"]
        if kind not in {*media.KINDS, "sheet", "image"}:
            raise ValueError("请选择素材类型")
        name = str(data["name"]).strip() or "未命名素材"
        conn.execute("BEGIN IMMEDIATE")
        uid = insert(
            conn,
            name,
            kind,
            (im, *media.grid(data, im)),
            parent=data.get("family"),
            fps=media.bounded(data.get("fps", 10), 1, 30),
        )
        return {"id": uid}
    if endpoint == "star":
        conn.execute("UPDATE assets SET star=1-star WHERE family=?", (data["family"],))
        return {}
    if endpoint == "cancel":
        if not conn.execute(
            "UPDATE jobs SET status='cancelled' WHERE id=? AND status='queued'", (data["id"],)
        ).rowcount:
            raise ValueError("仅能取消待处理任务")
        return {}
    if endpoint == "retry":
        return orders.retry(conn, data["id"])
    if endpoint == "preferences":
        if not logged_in():
            raise ValueError("请先登录 ChatGPT 再设置默认模型")
        return orders.preferences(conn, data)
    raise ValueError("未知操作")


def as_url(raw):
    return "data:image/png;base64," + base64.b64encode(raw).decode()


class Studio(BaseHTTPRequestHandler):
    def reply(self, content, mime="application/json", code=200):
        if mime == "application/json":
            content = json.dumps(content, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        )
        self.send_header("Cache-Control", "no-store" if mime == "application/json" else "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def allowed(self):
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return (
            host in (f"localhost:{PORT}", f"127.0.0.1:{PORT}")
            and (not origin or origin == "http://" + host)
            and self.headers.get("Sec-Fetch-Site") != "cross-site"
        )

    def do_GET(self):
        if not self.allowed():
            return self.reply({}, code=403)
        path = urlsplit(self.path).path
        if path == "/api/state":
            with db() as conn:
                assets = [dict(row) for row in conn.execute("SELECT * FROM assets ORDER BY rowid DESC")]
                jobs = [
                    dict(row)
                    for row in conn.execute(
                        "SELECT id,name,kind,status,asset,error,created,batch,parent,stage,product!='' AS packaged, json_extract(spec,'$.view') AS view, json_extract(spec,'$.mode') AS mode, json_extract(spec,'$.action') AS action, json_extract(spec,'$.cells') AS cells FROM jobs ORDER BY rowid DESC"
                    )
                ]
                return self.reply({"assets": assets, "jobs": jobs})
        if path == "/api/models":
            ready = logged_in()
            with db() as conn:
                return self.reply(
                    {
                        "codex": ready,
                        "clip": bool(shutil.which("ffmpeg")),
                        "models": forge.model_catalog(ready),
                        "defaults": orders.preferences(conn),
                    }
                )
        match = re.fullmatch("/api/(bundle|collection|preview)/([a-f0-9]{32})", path)
        if match:
            op, uid = match.groups()
            with db() as conn:
                if op == "preview":
                    job = conn.execute(
                        "SELECT product FROM jobs WHERE id=? AND status='done' AND kind='scene'", (uid,)
                    ).fetchone()
                    if not job or not job["product"]:
                        return self.reply({}, code=404)
                    page = DATA / job["product"] / "preview/preview.html"
                    if not page.is_file():
                        return self.reply({}, code=404)
                    html = page.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.send_header(
                        "Content-Security-Policy",
                        "sandbox allow-scripts; default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'self'",
                    )
                    self.end_headers()
                    return self.wfile.write(html)
                with tempfile.TemporaryFile() as stream:
                    try:
                        orders.archive(conn, DATA, uid, op == "collection", stream)
                    except ValueError as e:
                        return self.reply({"error": str(e)}, code=409)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(stream.tell()))
                    self.send_header("Content-Disposition", f'attachment; filename="forge-{uid[:8]}.zip"')
                    self.end_headers()
                    stream.seek(0)
                    return shutil.copyfileobj(stream, self.wfile)
        if re.fullmatch("/api/file/[a-f0-9]{32}[.](png|webp)", path):
            file = DATA / Path(path).name
        else:
            file = (WEB / (path.lstrip("/") or "index.html")).resolve()
            if WEB not in file.parents:
                return self.reply({}, code=404)
        if not file.is_file():
            return self.reply({"error": "未找到文件"}, code=404)
        self.reply(file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    def do_POST(self):
        if not self.allowed() or self.headers.get_content_type() != "application/json":
            return self.reply({}, code=403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 48 * 1024 * 1024:
                return self.reply({"error": "上传总大小请控制在 35 MB 以内"}, code=413)
            data = json.loads(self.rfile.read(length))
            endpoint = self.path.removeprefix("/api/")
            with TOOLS:
                if endpoint == "tool":
                    im, cols, rows, count = media.tool(data)
                    return self.reply(
                        {"source": as_url(media.png(im)), "cols": cols, "rows": rows, "count": count}
                    )
                if endpoint == "export":
                    return self.reply(*media.export(media.read(media.decode(data["source"])), data))
                with db() as conn:
                    response = change(conn, endpoint, data)
                if "ids" in response:
                    READY.set()
                self.reply(response)
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            self.reply({"error": str(e)[:300]}, code=400)
        except Exception:  # noqa: BLE001 - return a generic response at the HTTP boundary
            traceback.print_exc()
            self.reply({"error": "处理失败，请检查文件与参数"}, code=500)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Studio)
    setup()
    threading.Thread(target=work, daemon=True).start()
    READY.set()
    url = f"http://127.0.0.1:{PORT}"
    print("Sprite Forge ·", url, flush=True)
    if os.environ.get("STUDIO_OPEN") == "1":
        webbrowser.open(url)
    server.serve_forever()
