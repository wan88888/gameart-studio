"""Production tools, project boundaries and signed releases. No model requests."""

import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import forge
import playmix
import server
import sync_playmix
import webapp
from database import jobs
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_platform import sandbox


class StudioProductionTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        root = forge.ROOT / "outputs"
        root.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=root)))
        self.enterContext(patch.object(server, "DATA", self.root))
        self.enterContext(patch.object(webapp.app.state, "run_worker", False))
        self.enterContext(patch("server.logged_in", return_value=True))
        self.enterContext(patch("providers.route", side_effect=AssertionError("no paid requests")))
        self.enterContext(patch("media.generate", side_effect=AssertionError("no model requests")))
        server.setup()
        self.api = self.enterContext(TestClient(webapp.app, base_url=f"http://127.0.0.1:{server.PORT}"))
        self.stills = [a for a in self.state()["assets"] if a["count"] == 1]

    def state(self):
        return self.api.get("/api/state").json()

    def post(self, path, code=200, **data):
        res = self.api.post("/api/" + path, json=data)
        self.assertEqual(res.status_code, code, res.text[:300])
        return res.json()

    def test_snapshots_and_reference(self):
        front, side = self.stills[0]["id"], self.stills[1]["id"]
        style = self.post("presets", kind="style", name="雨林", palette=["#ABCDEF"], size="1024x1536")["id"]
        profile = self.post(
            "presets", kind="profile", name="精灵", reference=front, side=side, costume="斗篷"
        )["id"]
        prompt = self.post("presets", kind="prompt", name="立绘", text="完整呈现{描述}")["id"]
        self.post("presets/" + prompt, action="star", version=1)
        self.assertEqual(self.state()["presets"][0]["star"], 1)
        item = {
            "kind": "character",
            "view": "侧面全身",
            "styleId": style,
            "profileId": profile,
            "promptId": prompt,
            "size": "1024x1024",
            "prompt": "精灵",
        }
        uid = self.post("generate", items=[item])["ids"][0]
        self.assertEqual(
            (self.root / uid / "reference.png").read_bytes(), (self.root / (side + ".png")).read_bytes()
        )
        self.post("presets", id=style, version=1, kind="style", name="秋日")
        self.post("presets", 400, id=style, version=1, kind="style", name="旧版")
        with server.db() as conn:
            saved = json.loads(conn.scalar(select(jobs.c.spec).where(jobs.c.id == uid)))
        self.assertEqual(saved["production"]["style"]["name"], "雨林")
        self.assertIn("完整呈现精灵", saved["prompt"])
        self.assertIn("斗篷", saved["prompt"])
        self.assertIn("#ABCDEF", saved["prompt"])
        self.assertEqual(saved["size"], "1024x1536")
        project = self.post("projects", name="测试")["id"]
        self.post("generate?project=" + project, 400, items=[item])
        self.post("presets?project=" + project, 400, name="外部素材", kind="profile", reference=front)

    def test_excel_and_links(self):
        data = self.api.get("/api/batch-template").content
        items = self.post("spreadsheet", source=server.as_url(data))
        self.assertEqual(len(items), 5)
        self.assertEqual([v["action"] for v in items if v["kind"] == "animation"], ["待机", "奔跑"])
        items.extend([{**items[0], "name": "B"}, {**items[1], "link": "B", "name": "B奔跑"}])
        self.post("generate", items=items, batch=True)
        tasks = self.state()["jobs"]
        parents = {j["name"]: j["id"] for j in tasks if j["kind"] == "character"}
        for j in tasks:
            if j["kind"] == "animation":
                self.assertEqual(j["parent"], parents["B" if j["name"] == "B奔跑" else "森林精灵"])
        for text in [
            "名称,类型,描述,动作\na,动画,人物,待机",
            "名称,类型,描述\n" + "a,角色,测试\n" * 101,
            "名称,类型,描述,风格模板\na,道具,测试,不存在",
        ]:
            self.post("spreadsheet", 400, source=server.as_url(text.encode()))

    def test_flow_and_new_versions(self):
        flow = self.post("presets", kind="flow", name="缩放", steps=["trim", "scale", "align"], scale=50)[
            "id"
        ]
        a = self.stills[0]
        export = self.api.post("/api/run-flow", json={"asset": a["id"], "flow": flow})
        self.assertEqual(export.status_code, 200, export.content[:100])
        with ZipFile(io.BytesIO(export.content)) as z:
            self.assertTrue(any(f.endswith(".png") for f in z.namelist()))
        self.post("presets", 400, kind="flow", name="无效", steps=["align", "slice"])
        asset = self.post(
            "save",
            kind="effect",
            name="烟花",
            source=server.as_url((self.root / (a["id"] + ".png")).read_bytes()),
        )["id"]
        self.post(
            "generate",
            items=[
                {
                    "kind": "effect",
                    "name": "烟花2",
                    "size": "1024x1024",
                    "mode": "fx",
                    "flowId": flow,
                    "revisionOf": asset,
                }
            ],
        )
        self.assertTrue(server.process_next())
        j = self.state()["jobs"][0]
        self.assertEqual(j["status"], "done", j["error"])
        b = next(x for x in self.state()["assets"] if x["id"] == j["asset"])
        self.assertEqual((b["version"], b["family"]), (2, asset))
        self.assertTrue(list((self.root / j["id"]).rglob("workflow.zip")))

    def test_approval_and_sync(self):
        uid = self.stills[0]["id"]
        auth = self.post("integrations/playmix", enable=True)
        headers = {"Authorization": "Bearer " + auth["token"]}
        route = "/api/playmix/default"
        self.assertEqual(self.api.get(route + "/manifest", headers=headers).json()["assets"], [])
        self.assertEqual(self.api.get("/api/state", headers=headers).status_code, 401)
        self.assertEqual(self.api.get(route + "/files/" + uid + ".png", headers=headers).status_code, 404)
        self.assertEqual(self.api.get("/api/playmix/other/manifest", headers=headers).status_code, 401)
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.headers, self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                return

        with (
            HTTPServer(("127.0.0.1", 0), Handler) as receiver,
            patch.dict(os.environ, STUDIO_PLAYMIX_CALLBACK=f"http://127.0.0.1:{receiver.server_port}/notify"),
        ):
            receiver.timeout = 5
            thread = threading.Thread(target=receiver.handle_request, daemon=True)
            thread.start()
            self.post("feedback/" + uid, action="submit", assignee="本机工作区")
            self.assertTrue(playmix.dispatch(server.db, self.root))
            thread.join(6)
            h, raw = received[0]
            self.assertEqual(json.loads(raw)["event"], "asset.submitted")
            self.assertTrue(
                sync_playmix.verify_callback(
                    auth["signing"], h["X-Studio-Time"], raw, h["X-Studio-Signature"]
                )
            )
            self.assertFalse(
                sync_playmix.verify_callback(
                    auth["signing"], h["X-Studio-Time"], b"tamper", h["X-Studio-Signature"]
                )
            )
        self.post("feedback/" + uid, 400, action="revise")
        self.post("feedback/" + uid, action="revise", note="修正边缘")
        self.post("feedback/" + uid, action="accepted")
        self.post("feedback/" + uid, action="comment", note="发布")
        self.assertEqual(len(self.state()["feedback"][uid]), 4)
        self.post("trash", 400, family=uid)
        other = self.post(
            "save",
            kind="item",
            name="新版",
            family=uid,
            source=server.as_url((self.root / (uid + ".png")).read_bytes()),
        )["id"]
        self.api.headers.update(headers)
        try:
            self.assertEqual(sync_playmix.sync(self.api, "default", self.root), 1)
            self.assertEqual(sync_playmix.sync(self.api, "default", self.root), 0)
            self.assertEqual(
                json.loads((self.root / "GameArtStudio/default/index.json").read_text())["assets"][0]["id"],
                uid,
            )
        finally:
            del self.api.headers["Authorization"]
        self.post("feedback/" + other, action="accepted")
        self.assertEqual(self.api.get(route + "/manifest", headers=headers).json()["assets"][0]["id"], other)
        self.post("feedback/" + other, action="pending")
        self.assertEqual(self.api.get(route + "/manifest", headers=headers).json()["assets"][0]["id"], uid)
        self.post("integrations/playmix", enable=False)
        self.assertEqual(self.api.get(route + "/manifest", headers=headers).status_code, 401)
