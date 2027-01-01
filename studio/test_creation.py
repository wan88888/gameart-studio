"""Creation, review and export regressions against an isolated project."""

import io
import json
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import server
import webapp
from fastapi.testclient import TestClient
from PIL import Image
from test_platform import sandbox


class CreationTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        folder = server.ROOT / "outputs"
        folder.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=folder)))
        self.enterContext(patch.object(server, "DATA", self.root))
        self.enterContext(patch.object(webapp.app.state, "run_worker", False))
        self.enterContext(patch("server.logged_in", return_value=True))
        self.enterContext(patch("providers.route", side_effect=AssertionError("No paid calls")))
        self.draw = self.enterContext(patch("forge.image", side_effect=AssertionError("No Codex calls")))
        server.setup()
        self.api = self.enterContext(TestClient(webapp.app, base_url=f"http://127.0.0.1:{server.PORT}"))
        with server.db(True) as conn:
            sheet = Image.new("RGBA", (32, 32), "blue")
            sheet.paste("green", (16, 16, 32, 32))
            self.aid = server.insert(conn, "动作", "animation", (sheet, 2, 2, 4))

    def state(self):
        return self.api.get("/api/state").json()

    def post(self, path, code=200, **body):
        response = self.api.post("/api/" + path, json=body)
        self.assertEqual(response.status_code, code, response.content[:200])
        return response

    def test_review_repair_and_delivery(self):
        uid = self.aid
        project = self.post("projects", name="独立项目").json()["id"]
        self.post("library?project=" + project, 400, ids=[uid], op="trash")
        self.post("library", 400, ids=[uid], op="delivery")
        self.post("library", ids=[uid], op="move", folder="玩家/行走")
        self.post("library", ids=[uid], op="tags", tags=["战斗", "战斗", "蓝色"])
        self.post("library", 400, ids=[uid, "unknown"], op="star")
        mark = dict(frame=4, x=0, y=0)
        self.post("feedback/" + uid, action="revise", note="边缘", mark=mark)
        self.assertEqual(self.state()["feedback"][uid][-1]["mark"], mark)
        self.post("feedback/" + uid, 400, action="comment", note="帧", mark={**mark, "frame": 5})
        new = self.post("assets/" + uid + "/repair", dots=[dict(**mark, radius=4, color="erase")]).json()[
            "id"
        ]
        with Image.open(self.root / (new + ".png")) as im:
            self.assertEqual(im.getpixel((16, 16))[3], 0)
            self.assertEqual(im.getpixel((15, 16))[3], 255)
            self.assertEqual(im.getpixel((16, 15))[3], 255)
        fresh = self.post("assets/" + uid + "/restore-version").json()["id"]
        a = next(a for a in self.state()["assets"] if a["id"] == fresh)
        self.assertEqual(
            (a["version"], a["folder"], a["tags"], a["origin"], a["star"]),
            (3, "玩家/行走", "战斗,蓝色", uid, 0),
        )
        self.assertEqual(
            (self.root / (uid + ".png")).read_bytes(), (self.root / (fresh + ".png")).read_bytes()
        )
        self.post("feedback/" + fresh, action="accepted")
        self.post("library", ids=[fresh], op="delivery")
        self.assertEqual([x["id"] for x in self.state()["assets"] if x["delivery"]], [fresh])
        self.post("feedback/" + fresh, action="pending")
        self.assertFalse(any(x["delivery"] for x in self.state()["assets"]))

    def test_presets(self):
        self.post("delivery", 400, ids=[self.aid], preset="playmix")
        self.post("feedback/" + self.aid, action="accepted")
        for name, file in [
            ("generic", "atlas.json"),
            ("art", "frames/003.png"),
            ("cocos", "sheet.plist"),
            ("unity", "Editor/GameArtImport.cs"),
            ("godot", "frames.tres"),
            ("preview", "preview.mp4"),
            ("playmix", "index.json"),
        ]:
            with self.subTest(name):
                raw = self.post("delivery", ids=[self.aid], preset=name).content
                with ZipFile(io.BytesIO(raw)) as z:
                    self.assertIsNone(z.testzip())
                    data = z.read(next(path for path in z.namelist() if path.endswith(file)))
                    if name == "preview":
                        self.assertEqual(data[4:8], b"ftyp")
                        self.assertTrue(any(p.endswith("preview.gif") for p in z.namelist()))
                    if name == "cocos":
                        self.assertEqual(len(plistlib.loads(data)["frames"]), 4)
                    if name == "generic":
                        self.assertEqual(json.loads(data)["frames"][3]["x"], 16)
                    if name == "playmix":
                        self.assertEqual(json.loads(data)["assets"][0]["id"], self.aid)

    def test_retry_reuses_model_and_completed_package(self):
        item = {"kind": "scene", "prompt": "森林", "size": "1024x1024", "view": "背景"}
        data = dict(
            requestId="one",
            items=[item],
            reference=server.as_url((self.root / (self.aid + ".png")).read_bytes()),
        )
        uid = self.post("generate", **data).json()["ids"][0]
        self.assertEqual(self.post("generate", **data).json()["ids"], [uid])
        self.draw.side_effect = None
        self.draw.return_value = self.root / (self.aid + ".png"), {"mock": True}
        with patch("world.build", side_effect=ValueError("process failure")):
            server.process_next()
        job = self.state()["jobs"][0]
        self.assertEqual(job["status"], "failed", job)
        token = next(t["preview"] for t in job["timeline"] if t.get("preview"))
        url = "/api/jobs/" + uid
        self.assertEqual(self.api.get(url + "/step/" + token).status_code, 200)
        self.assertEqual(self.api.get(url + "/settings").json()["fields"]["reference"], data["reference"])
        self.post("retry-many", ids=[uid])
        with (
            patch("server.insert", side_effect=ValueError("db failure")),
            patch("world.build", side_effect=lambda im, *args: (im, 1, 1, 1)),
        ):
            server.process_next()
        self.assertTrue(any("复用已完成的绘制" in t["label"] for t in self.state()["jobs"][0]["timeline"]))
        self.post("retry-many", ids=[uid])
        server.process_next()
        job = self.state()["jobs"][0]
        self.assertEqual(job["status"], "done", job)
        self.assertIn("复用已完成的资源包", [t["label"] for t in job["timeline"]])
        self.assertEqual(self.draw.call_count, 1)

    def test_revision_keeps_the_original_style_and_family(self):
        style = self.post("presets", kind="style", name="原配色", palette=["#FF00FF"]).json()["id"]
        item = dict(kind="scene", size="1024x1024", view="背景", styleId=style, prompt="深海")
        self.draw.side_effect = None
        self.draw.return_value = self.root / (self.aid + ".png"), {"mock": True}
        with patch("world.build", side_effect=lambda im, *args: (im, 1, 1, 1)):
            uid = self.post("generate", items=[item]).json()["ids"][0]
            server.process_next()
            original = self.state()["jobs"][0]["asset"]
            self.post("presets", kind="style", id=style, version=1, name="新配色", palette=["#00FF00"])
            copied = self.api.get(f"/api/jobs/{uid}/settings").json()
            self.assertEqual(copied["snapshots"][0]["name"], "原配色")
            self.post("generate", 400, items=[dict(item, replay=uid, revisionOf=self.aid)])
            self.post("generate", items=[dict(item, replay=uid, revisionOf=original)])
            server.process_next()
        revised = next(a for a in self.state()["assets"] if a["family"] == original and a["version"] == 2)
        self.assertIn("#FF00FF", revised["prompt"])
        self.assertNotIn("#00FF00", revised["prompt"])

    def test_timing_roundtrip(self):
        source = server.as_url((self.root / (self.aid + ".png")).read_bytes())
        body = dict(source=source, name="可变时长", kind="animation", cols=2, rows=2, count=4, fps=10)
        track = {"policy": "pingpong", "durationsMs": [50, 60, 130, 220]}
        self.post("save", 400, **body, timing={"durationsMs": [10]})
        self.post("save", 400, **body, timing={"policy": "invalid"})
        uid = self.post("save", **body, timing=track).json()["id"]
        new = self.post("assets/" + uid + "/restore-version").json()["id"]
        self.assertEqual(next(a["timing"] for a in self.state()["assets"] if a["id"] == new), track)
        for preset in ("unity", "godot", "preview"):
            with ZipFile(io.BytesIO(self.post("delivery", ids=[new], preset=preset).content)) as archive:
                meta = json.loads(
                    archive.read(next(n for n in archive.namelist() if n.endswith("atlas.json")))
                )
                self.assertEqual(meta["sequence"], [0, 1, 2, 3, 2, 1])
                self.assertEqual([f["durationMs"] for f in meta["frames"]], track["durationsMs"])
                if preset == "godot":
                    self.assertIn(
                        b'"duration":2.2',
                        archive.read(next(n for n in archive.namelist() if n.endswith(".tres"))),
                    )
        raw = self.post(
            "export", **body, timing=track, op="gif", gifPlays=1, gifScale=2, gifBackground="#abc"
        ).content
        with Image.open(io.BytesIO(raw)) as gif:
            self.assertNotIn("loop", gif.info)
            self.assertEqual(gif.size, (32, 32))
            total = 0
            for i in range(gif.n_frames):
                gif.seek(i)
                total += gif.info["duration"]
            self.assertEqual(total, 650)
        self.post("export", 400, **body, timing=track, op="gif", gifScale=99)
        self.post("export", **body, timing=track, op="engine")

    def test_gif_plays_and_cumulative_delays(self):
        sheet = Image.new("RGBA", (32, 8))
        for i, color in enumerate(("red", "blue", "green", "orange")):
            sheet.paste(color, (8 * i, 0, 8 * (i + 1), 8))
        stream = io.BytesIO()
        sheet.save(stream, "PNG")
        body = dict(source=server.as_url(stream.getvalue()), cols=4, rows=1, count=4, fps=12, op="gif")
        track = {"policy": "cycle", "durationsMs": [85, 81, 67, 67]}
        for plays, repeat in ((0, 0), (1, None), (2, 1), (3, 2), (100, 99)):
            raw = self.post("export", **body, timing=track, gifPlays=plays).content
            with Image.open(io.BytesIO(raw)) as gif:
                self.assertEqual(gif.info.get("loop"), repeat)
                delays = []
                for i in range(gif.n_frames):
                    gif.seek(i)
                    delays.append(gif.info["duration"])
                self.assertEqual(delays, [90, 80, 60, 70])

    def test_disconnected_rooms(self):
        grid = "se" + "." * 94
        good = self.post("check-rooms", cells=grid, size="768x512", split=2).json()
        self.assertNotEqual(good["status"], "fail")
        bad = self.post(
            "check-rooms", cells=grid[:48] + "x" * 12 + grid[60:], size="768x512", split=2
        ).json()
        self.assertEqual(bad["status"], "fail")
        self.assertTrue(bad["problems"])
