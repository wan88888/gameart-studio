"""Model routing regression tests. No external generation or valid credentials."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import forge
import providers
import server
import webapp
from fastapi.testclient import TestClient
from test_platform import sandbox

IMAGE = "openai/gpt-image-2.6-sunburst"
VIDEO = "xai/grok-imagine-video-1.5"
SECRET = "not-a-real-studio-credential"


class ModelTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        root = forge.ROOT / "outputs"
        root.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=root)))
        self.enterContext(patch.object(server, "DATA", self.root))
        self.enterContext(patch.object(server, "logged_in", return_value=False))
        self.enterContext(patch.object(webapp.app.state, "run_worker", False))
        server.setup()
        self.api = self.enterContext(TestClient(webapp.app, base_url=f"http://127.0.0.1:{server.PORT}"))

    def configure(self, p, remaining=1):
        res = self.api.post("/api/providers/" + p, json={"key": SECRET, "remaining": remaining})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn(SECRET, res.text)
        self.assertNotIn(SECRET, self.api.get("/api/models").text)
        self.assertFalse(SECRET.encode() in (self.root / "studio.sqlite").read_bytes())

    def mock_transport(self, sample):
        original = subprocess.run

        def fake(cmd, *args, **kwargs):
            if len(cmd) < 2 or not str(cmd[1]).endswith("/paid_route.py"):
                return original(cmd, *args, **kwargs)
            self.assertNotIn(SECRET, str(cmd))
            self.assertNotIn(SECRET, str(kwargs["env"]))
            data = json.loads(kwargs["input"])
            self.assertEqual(data["key"], SECRET)
            folder = Path(data["folder"]) / "result"
            folder.mkdir()
            result = folder / sample.name
            shutil.copyfile(sample, result)
            provider, model = data["model"].split("/", 1)
            receipt = {
                "status": "ok",
                "route": "api:" + provider,
                "kind": "video" if data["seconds"] else "image",
                "artifact": str(result),
                "model": model,
                "estimateUsd": 0.4,
                "sha256": hashlib.sha256(result.read_bytes()).hexdigest(),
            }
            if data["model"] == forge.OMNI:
                receipt["crop"] = {"x": 0.05, "y": 0, "width": 0.9, "height": 1}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(receipt), "")

        return patch("subprocess.run", side_effect=fake)

    def test_image_and_explicit_confirmation(self):
        self.configure("openai")
        item = {
            "kind": "character",
            "name": "角色",
            "prompt": "水精灵",
            "size": "1024x1024",
            "imageModel": IMAGE,
            "view": "正面全身",
            "style": "像素风",
        }
        body = {"items": [item]}
        self.assertEqual(self.api.post("/api/generate", json=body).status_code, 400)
        self.assertEqual(
            self.api.post(
                "/api/generate", json={"items": [item, item], "paidModels": [IMAGE, IMAGE]}
            ).status_code,
            400,
        )
        settings = self.api.get("/api/models").json()["defaults"]
        self.assertEqual(settings["imageModel"], "codex-image_gen")
        self.assertEqual(
            self.api.post("/api/preferences", json={**settings, "imageModel": IMAGE}).status_code, 200
        )
        body["paidModels"] = [IMAGE]
        uid = self.api.post("/api/generate", json=body).json()["ids"][0]
        with (
            self.mock_transport(forge.ROOT / "src/v040/aria-master.png"),
            patch("forge.image", side_effect=AssertionError),
        ):
            server.process_next()
        job = self.api.get("/api/jobs/" + uid).json()
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["model"], IMAGE)
        self.assertEqual(self.api.post("/api/generate", json=body).status_code, 400)
        self.assertNotIn(SECRET, self.api.get("/api/state").text)
        self.assertNotIn(SECRET, self.api.get("/api/workflow/" + uid).text)

    def test_video_pipeline(self):
        self.configure("xai")
        body = {
            "items": [
                {
                    "kind": "animation",
                    "action": "奔跑",
                    "style": "像素风",
                    "view": "侧面",
                    "size": "1536x1024",
                    "fps": 4,
                    "videoModel": VIDEO,
                }
            ],
            "reference": server.as_url((forge.ROOT / "src/v040/aria-master.png").read_bytes()),
            "paidModels": [VIDEO],
        }
        uid = self.api.post("/api/generate", json=body).json()["ids"][0]
        with (
            self.mock_transport(forge.ROOT / "src/video2dsprite-ryo/run-6s.mp4"),
            patch("forge.image", side_effect=AssertionError),
        ):
            server.process_next()
        job = self.api.get("/api/jobs/" + uid).json()
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["mode"], "i2v")
        self.assertEqual(job["model"], VIDEO)
        preview = self.api.get("/api/video/" + uid)
        self.assertEqual(preview.headers["content-type"], "video/mp4")
        self.assertGreater(len(preview.content), 1000)
        self.assertTrue((next((self.root / uid).glob("*/deliver/engine/verify-qa.json"))).is_file())

    def test_omni_explicit_selection_and_retry(self):
        self.configure("gemini", 2)
        model = forge.OMNI
        defaults = self.api.get("/api/models").json()["defaults"]
        self.assertEqual(defaults["videoModel"], "sprite")
        self.assertEqual(
            self.api.post("/api/preferences", json={**defaults, "videoModel": model}).status_code, 400
        )
        options = {"seconds": 6, "resolution": "1080p", "pin": True}
        item = dict(kind="animation", size="1536x1024", action="奔跑", fps=20, videoModel=model, omni=options)
        ref = forge.ROOT / "src/v040/aria-master.png"
        body = dict(items=[item], reference=server.as_url(ref.read_bytes()))
        self.assertEqual(self.api.post("/api/generate", json=body).status_code, 400)
        body["paidModels"] = [model]
        for change in ({"omni": dict(options, seconds=11)}, {"videoModel": VIDEO}):
            invalid = {**body, "items": [{**item, **change}]}
            self.assertEqual(self.api.post("/api/generate", json=invalid).status_code, 400)
        uid = self.api.post("/api/generate", json=body).json()["ids"][0]
        fields = self.api.get(f"/api/jobs/{uid}/settings").json()["fields"]
        self.assertEqual(fields["omni"], options)
        self.assertEqual(fields["fps"], 10)
        with patch("providers.route", side_effect=ValueError("offline")), patch("traceback.print_exc"):
            server.process_next()
        self.assertEqual(self.api.post("/api/retry", json={"id": uid}).status_code, 400)
        self.assertEqual(self.api.post("/api/retry", json={"id": uid, "paidModels": [model]}).status_code, 200)
        with (
            self.mock_transport(forge.ROOT / "src/video2dsprite-ryo/run-6s.mp4") as runner,
            patch("forge.image", side_effect=AssertionError),
        ):
            server.process_next()
        job = self.api.get("/api/jobs/" + uid).json()
        self.assertEqual(job["status"], "done", job)
        payloads = [json.loads(c.kwargs["input"]) for c in runner.call_args_list
                    if c.args and len(c.args[0]) > 1 and str(c.args[0][1]).endswith("/paid_route.py")]
        self.assertEqual([p["omni"] for p in payloads], [options])
        self.assertTrue(any(c.args and "crop=iw*0.900000" in str(c.args[0]) for c in runner.call_args_list))
        self.assertEqual(self.api.get("/api/video/" + uid).headers["content-type"], "video/mp4")
        self.assertTrue(next((self.root / uid).glob("*/deliver/engine/verify-qa.json")).is_file())

    def test_omni_native_dry_run(self):
        (self.root / "prompt.txt").write_text("offline")
        options = {"seconds": 6, "resolution": "1080p", "pin": True}
        _, receipt = providers.route(
            self.root, forge.OMNI, [forge.ROOT / "src/v040/aria-master.png"], seconds=6, omni=options, dry=True
        )
        self.assertEqual(receipt["route"], "api:gemini")
        self.assertEqual(receipt["durationUsed"], 6)
        self.assertTrue(receipt["lastFrameUsed"])
        self.assertGreater(receipt["estimateUsd"], 0)
        self.assertLess(receipt["crop"]["width"], 1)
        self.assertFalse((self.root / "result").exists())

    def test_revoke_pending_and_retry(self):
        self.configure("openai")
        body = {
            "items": [{"kind": "item", "prompt": "宝箱", "imageModel": IMAGE, "size": "1024x1024"}],
            "paidModels": [IMAGE],
        }
        uid = self.api.post("/api/generate", json=body).json()["ids"][0]
        self.api.post("/api/providers/openai", json={"remove": True})
        self.configure("openai")
        with (
            patch("media.generate", side_effect=lambda spec, folder: providers.reserve(folder, IMAGE)),
            patch("traceback.print_exc"),
        ):
            server.process_next()
        job = self.api.get("/api/jobs/" + uid).json()
        self.assertIn("变更", job["error"])
        self.assertEqual(self.api.post("/api/retry", json={"id": uid}).status_code, 400)
        self.assertEqual(
            self.api.post("/api/retry", json={"id": uid, "paidModels": [IMAGE]}).status_code, 200
        )

    def test_retirement_on_calendar_boundary(self):
        old = "openai/gpt-image-2"
        self.configure("openai")
        with patch.object(forge.native_models, "TODAY", date(2027, 2, 9)):
            item = next(m for m in self.api.get("/api/models").json()["models"] if m["id"] == old)
            self.assertTrue(item["enabled"])
            self.assertIn("2027-02-10", item["notice"])
            providers.validate(old, forge.MOTION_MODE)
        with patch.object(forge.native_models, "TODAY", date(2027, 2, 10)):
            self.assertNotIn(old, providers.choices())
            self.assertFalse(
                any(m["id"] == old and m["enabled"] for m in self.api.get("/api/models").json()["models"])
            )
            with self.assertRaisesRegex(ValueError, "停用"):
                providers.validate(old, forge.MOTION_MODE)

    def test_xai_direct_upload_dry_run(self):
        (self.root / "prompt.txt").write_text("video")
        with (
            patch.dict(os.environ, STUDIO_XAI_UPLOAD="1", STUDIO_S3_BUCKET="test"),
            patch("storage.client") as client,
        ):
            client.return_value.generate_presigned_url.return_value = (
                "https://example.invalid/upload?token=private"
            )
            _, receipt = providers.route(
                self.root, VIDEO, [forge.ROOT / "src/v040/aria-master.png"], seconds=4, dry=True
            )
            self.assertNotIn("private", json.dumps(receipt))
            self.assertEqual(client.return_value.generate_presigned_url.call_args.kwargs["HttpMethod"], "PUT")
            client.return_value.generate_presigned_url.return_value = "http://example.invalid/upload"
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                providers.route(self.root, VIDEO, [], seconds=4, dry=True)

    def test_native_dry_run(self):
        (self.root / "prompt.txt").write_text("test dry run")
        for model in (IMAGE, "openai/gpt-image-2.6-flare", "gemini/gemini-nano-banana-3", VIDEO):
            _, receipt = providers.route(
                self.root,
                model,
                [forge.ROOT / "src/v040/aria-master.png"],
                size="1024x1024",
                seconds=4,
                dry=True,
            )
            self.assertEqual(receipt["model"], model.split("/", 1)[1])
        self.assertFalse((self.root / "result").exists())
