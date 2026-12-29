"""Network and migration contracts, using temporary SQLite databases only."""

import os
import secrets
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server
import webapp
from fastapi.testclient import TestClient


def sandbox(test):
    test.enterContext(
        patch.dict(
            os.environ,
            {
                "STUDIO_TEAM": "0",
                "STUDIO_DATABASE_URL": "",
                "STUDIO_REDIS_URL": "",
                "STUDIO_S3_BUCKET": "",
                "STUDIO_XAI_UPLOAD": "0",
                "STUDIO_PLAYMIX_CALLBACK": "",
                "STUDIO_HOSTS": "",
            },
        )
    )


class PlatformTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DATA", root))
        self.enterContext(patch.object(webapp.app.state, "run_worker", False))
        self.enterContext(patch("server.logged_in", return_value=False))
        self.api = self.enterContext(TestClient(webapp.app, base_url=f"http://127.0.0.1:{server.PORT}"))

    def test_legacy_migration(self):
        with sqlite3.connect(server.DATA / "studio.sqlite") as c:
            c.executescript("""
                CREATE TABLE jobs(id TEXT PRIMARY KEY,name TEXT,kind TEXT,spec TEXT,status TEXT,asset TEXT,error TEXT,created INTEGER);
                INSERT INTO jobs VALUES('old','任务','scene','{}','done','asset','',1);
                CREATE TABLE preferences(id INTEGER PRIMARY KEY,config TEXT);
                INSERT INTO preferences VALUES(1,'{"fps":7}');
            """)
        c.close()
        server.setup()
        server.setup()
        self.assertEqual(self.api.get("/api/models").json()["defaults"], {"fps": 7})
        data = self.api.get("/api/state").json()
        self.assertEqual(len(data["assets"]), 8)
        self.assertEqual(data["jobs"][0]["id"], "old")
        self.assertEqual(data["jobs"][0]["qc"], "")
        self.assertEqual(self.api.get("/api/workflow/old").json(), None)

    def test_login_permissions_token_and_revocation(self):
        admin = secrets.token_urlsafe(16)
        os.environ.update(STUDIO_TEAM="1", STUDIO_ADMIN_PASSWORD=admin)
        server.setup()
        self.assertEqual(self.api.get("/api/state").status_code, 401)
        credentials = {"name": "admin", "password": admin}
        self.assertEqual(self.api.post("/api/login", json=credentials).status_code, 200)
        account = {"name": "team", "password": secrets.token_urlsafe(16)}
        uid = self.api.post("/api/users", json={**account, "role": "viewer"}).json()["id"]
        with TestClient(webapp.app, base_url=self.api.base_url) as user:
            result = user.post("/api/login", json=account).json()
            user.cookies.clear()
            user.headers["Authorization"] = "Bearer " + result["access_token"]
            self.assertEqual(user.get("/api/me").json()["role"], "viewer")
            self.assertEqual(user.get("/api/state").status_code, 200)
            self.assertEqual(user.post("/api/projects", json={"name": "denied"}).status_code, 403)
            self.assertEqual(user.post("/api/save", json={}).status_code, 403)
            self.assertEqual(user.get("/api/users").status_code, 403)
            self.assertEqual(self.api.post("/api/users/" + uid, json={"role": "editor"}).status_code, 200)
            self.assertEqual(user.get("/api/state").status_code, 401)
            user.headers.pop("Authorization")
            user.post("/api/login", json=account)
            self.assertEqual(user.post("/api/projects", json={"name": "新项目"}).status_code, 200)
            config = {"key": "test-only-key", "remaining": 2}
            self.assertEqual(user.post("/api/providers/xai", json=config).status_code, 403)
            self.assertEqual(self.api.post("/api/providers/xai", json=config).status_code, 200)
            model = "xai/grok-imagine-image"
            body = {
                "items": [{"kind": "ui", "imageModel": model, "prompt": "test", "size": "1024x1024"}],
                "paidModels": [model],
            }
            self.assertEqual(user.post("/api/generate", json=body).status_code, 400)
            self.api.post("/api/providers/xai", json={**config, "editors": True})
            self.assertEqual(user.post("/api/generate", json=body).status_code, 200)
            self.assertNotIn(config["key"], user.get("/api/models").text)
            self.assertEqual(user.get("/api/users").status_code, 403)
            user.post("/api/logout", json={})
            self.assertEqual(user.get("/api/state").status_code, 401)

    def test_projects_socket_and_permissions(self):
        server.setup()
        asset = self.api.get("/api/state").json()["assets"][0]
        self.assertEqual(
            self.api.get("/api/state", headers={"Origin": "https://invalid.test"}).status_code, 403
        )
        with self.api.websocket_connect(f"ws://127.0.0.1:{server.PORT}/api/events") as events:
            start = events.receive_json()["revision"]
            project = self.api.post("/api/projects", json={"name": "沙漠"}).json()["id"]
            self.assertGreater(events.receive_json()["revision"], start)
        params = {"project": project}
        self.assertFalse(self.api.get("/api/state", params=params).json()["assets"])
        self.assertEqual(self.api.get("/api/file/" + asset["id"] + ".png", params=params).status_code, 404)
        self.assertEqual(
            self.api.post("/api/trash", params=params, json={"family": asset["family"]}).status_code, 400
        )
        spec = {"kind": "effect", "mode": "fx", "size": "1024x1024", "view": "爆炸特效"}
        result = self.api.post("/api/generate", params=params, json={"items": [spec]})
        uid = result.json()["ids"][0]
        self.assertEqual(self.api.get("/api/jobs/" + uid).status_code, 404)
        self.assertEqual(self.api.post("/api/cancel", json={"id": uid}).status_code, 400)

        def cancel(root, job, item, stage, *args):
            self.api.post("/api/cancel", params=params, json={"id": uid})
            stage("保存资源包")
            self.fail("取消后不得继续入库")

        with patch("server.orders.produce", side_effect=cancel):
            server.process_next()
        self.assertEqual(self.api.get("/api/jobs/" + uid, params=params).json()["status"], "cancelled")
        self.assertEqual(self.api.post("/api/retry", params=params, json={"id": uid}).status_code, 200)
        self.assertIn("/api/generate", self.api.get("/openapi.json").json()["paths"])
