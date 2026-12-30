"""Integration tests for Forge outputs. No model requests."""

import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import forge
import jobs
import media
import server
import workflows
import world
from test_platform import sandbox


class ProductionTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        (forge.ROOT / "outputs").mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=forge.ROOT / "outputs")
        self.addCleanup(temp.cleanup)
        self.addCleanup(setattr, server, "DATA", server.DATA)
        server.DATA = Path(temp.name)
        server.setup()

    def test_permissions(self):
        with server.db() as conn:
            for key in ("videoModel", "imageModel"):
                with self.assertRaises(ValueError):
                    jobs.preferences(conn, {**jobs.PREFERENCES, key: "unauthorized"})
                with self.assertRaises(ValueError):
                    server.enqueue(
                        conn, {"items": [{"kind": "scene", "size": "1024x1024", key: "unauthorized"}]}
                    )
            self.assertEqual(jobs.preferences(conn), jobs.PREFERENCES)
            self.assertEqual(
                [m["id"] for m in forge.model_catalog(True) if m["enabled"]], [forge.IMAGE_MODEL]
            )
            self.assertFalse(any(m["enabled"] for m in forge.model_catalog(False)))

    @patch("forge.run")
    def test_codex_receipt(self, run):
        folder = server.DATA / "request"
        result = folder / "result/output.png"
        result.parent.mkdir(parents=True)
        result.write_bytes((forge.ROOT / "src/v040/aria-master.png").read_bytes())
        receipt = {
            "status": "ok",
            "route": "local:codex-cli",
            "kind": "image",
            "model": forge.IMAGE_MODEL,
            "estimateUsd": 0,
            "artifact": str(result),
            "sha256": hashlib.sha256(result.read_bytes()).hexdigest(),
        }
        run.return_value = json.dumps(receipt)
        self.assertEqual(forge.image(folder, "1024x1024", [])[0], result)
        self.assertEqual(
            run.call_args.args[:5], ("generate2dmedia", "route_media", "image", "--route", "codex-cli")
        )
        for override in (
            {"route": "auto"},
            {"model": "other"},
            {"estimateUsd": 1},
            {"sha256": "wrong"},
            {"artifact": str(forge.ROOT / "src/v040/aria-master.png")},
        ):
            run.return_value = json.dumps(receipt | override)
            with self.assertRaises(ValueError):
                forge.image(folder, "1024x1024", [])

    def test_guide_and_qc(self):
        spec = {"kind": "scene", "mode": "ai", "view": "俯视地图", "style": "像素风"}
        with workflows.tracking(spec, server.DATA) as trace:
            text = workflows.map_prompt(spec, False)
            self.assertNotIn("first reference", text)
            self.assertIn("俯视地图 / 像素风", text)
            self.assertNotIn("[", text)
            forge.write(
                server.DATA / "check.json",
                {"qa": {"checks": [{"id": "demo", "status": "fail", "value": 2}]}},
            )
        self.assertEqual(trace["qc"], "fail")
        self.assertEqual(trace["findings"][0]["check"]["value"], 2)
        self.assertEqual(trace["status"], "needs-visual-review")
        self.assertEqual({g["skill"] for g in trace["guides"]}, {"generate2dmap", "generate2dmedia"})

    @patch("server.logged_in", return_value=True)
    def test_linked_retry_and_download(self, _):
        base = {"size": "1024x1024", "prompt": "test"}
        items = [{**base, "kind": "animation", "action": "跳跃"}, {**base, "kind": "character"}]
        with server.db() as conn:
            group = server.enqueue(conn, {"items": items})
            parent, child = group["ids"]
            server.change(conn, "cancel", {"id": parent})
        server.process_next()
        with server.db() as conn:
            self.assertEqual(
                conn.exec_driver_sql("SELECT stage FROM jobs WHERE id=?", (child,)).fetchone()[0], "blocked"
            )
            with self.assertRaises(ValueError):
                jobs.archive(conn, server.DATA, group["batch"], True, io.BytesIO())
            server.change(conn, "retry", {"id": parent})

        def render(folder, size, references):
            source = folder / "source.png"
            if folder.parent.name == parent:
                self.assertEqual(size, "1024x1024")
                self.assertTrue((folder / "brief/spec.json").is_file())
                shutil.copyfile(forge.ROOT / "src/v040/aria-master.png", source)
            else:
                self.assertEqual(
                    references, [folder / "master/master.png", folder / "deliver/guide/guide.png"]
                )
                self.assertTrue(all(p.is_file() for p in references))
                self.assertTrue((folder / "plan/set_plan.json").is_file())
                media.read((forge.ROOT / "studio/public/art/jump.webp").read_bytes()).save(source)
            return source, {"route": "test-fixture"}

        with patch("forge.image", side_effect=render):
            for _ in range(2):
                self.assertTrue(server.process_next())
        stream = io.BytesIO()
        with server.db() as conn:
            for status, error in conn.exec_driver_sql("SELECT status,error FROM jobs"):
                self.assertEqual(status, "done", error)
            with self.assertRaises(ValueError):
                server.change(conn, "review", {"id": child, "verdict": "invalid"})
            server.change(conn, "review", {"id": child, "verdict": "revise", "note": "核对角色"})
            jobs.archive(conn, server.DATA, group["batch"], True, stream)
        with ZipFile(stream) as z:
            self.assertEqual(json.loads(z.read("collection.json"))[1]["parent"], parent)
            master = json.loads(z.read("01-character/master/master.json"))
            action = json.loads(z.read("02-animation/action.json"))
            self.assertEqual(master["files"]["master"]["sha256"], action["source"])
            self.assertEqual(json.loads(z.read("02-animation/studio-review.json"))["note"], "核对角色")
            self.assertNotIn("01-character/studio-review.json", z.namelist())
            trace = json.loads(z.read("02-animation/workflow.json"))
            executed = {step["tool"] for step in trace["steps"]}
            self.assertTrue(
                {
                    "sprite_set.py",
                    "plan_guide.py",
                    "generate2dsprite.py",
                    "sheet_qc.py",
                    "scale_frames.py",
                    "finish_frames.py",
                    "export_engine.py",
                }
                <= executed
            )
            self.assertIn("02-animation/sprite/formats/engine-export.json", z.namelist())
            self.assertIn("02-animation/engine/jump.webm", z.namelist())
            self.assertNotIn("reference.png", "".join(z.namelist()))
            self.assertEqual(json.loads(z.read("02-animation/engine/verify-qa.json"))["status"], "pass")

    def test_disconnected_layout(self):
        w, h, cells = world.layout("1536x1024")
        grid = list(cells)
        for y in range(h):
            grid[y * w + 7] = "b"
        with self.assertRaisesRegex(ValueError, "无法连通"):
            world.layout("1536x1024", "".join(grid))

    def test_tile_edges(self):
        source = media.read((forge.ROOT / "studio/public/art/sample-1.webp").read_bytes())
        tile, *_ = world.repeatable(source, server.DATA)
        bundle = forge.load(server.DATA / "tiles/terrain-bundle.json")
        self.assertEqual(bundle["grid"]["output_tile_size"], [128, 128])
        self.assertEqual(tile.crop((0, 0, 1, 1024)).tobytes(), tile.crop((1023, 0, 1024, 1024)).tobytes())
        self.assertEqual(tile.crop((0, 0, 1024, 1)).tobytes(), tile.crop((0, 1023, 1024, 1024)).tobytes())

    def test_video_without_login(self):
        item = {
            "kind": "animation",
            "mode": "video",
            "action": "奔跑",
            "size": "1536x1024",
            "fps": 8,
            "findCycle": True,
        }
        url = server.as_url((forge.ROOT / "src/video2dsprite-ryo/run-6s.mp4").read_bytes())
        with (
            patch("server.logged_in", return_value=False),
            patch("media.generate", side_effect=AssertionError),
        ):
            with server.db() as conn:
                server.enqueue(conn, {"items": [item], "video": url})
            server.process_next()
        with server.db() as conn:
            row = conn.exec_driver_sql("SELECT * FROM jobs").mappings().first()
        self.assertEqual(row["status"], "done", row["error"])
        engine = server.DATA / row["product"] / "engine"
        self.assertTrue((engine.parent / "registered/registration.json").is_file())
        executed = {step["tool"] for step in forge.load(engine.parent / "workflow.json")["steps"]}
        self.assertTrue({"register_clip.py", "gait_loop.py", "engine_export.py"} <= executed)
        self.assertTrue(forge.load(engine / "animation.json")["loop"])
        self.assertTrue((engine / "run.webm").exists())

    def test_idle_pingpong_package(self):
        item = {
            "kind": "animation",
            "mode": "video",
            "action": "待机",
            "size": "1536x1024",
            "fps": 4,
            "playback": "pingpong",
            "keyMode": "none",
        }
        url = server.as_url((forge.ROOT / "src/video2dsprite-ryo/run-6s.mp4").read_bytes())
        with server.db() as conn:
            server.enqueue(conn, {"items": [item], "video": url})
        server.process_next()
        with server.db() as conn:
            job = conn.exec_driver_sql("SELECT * FROM jobs").mappings().first()
        self.assertEqual(job["status"], "done", job["error"])
        dest = server.DATA / job["product"]
        meta = forge.load(dest / "engine/animation.json")
        self.assertEqual(meta["loopPolicy"], "cycle")
        self.assertTrue(meta["pingpongBaked"])
        self.assertEqual(meta["sourceIndices"][-1], 1)
        self.assertEqual(forge.load(dest / "asset.json")["timing"]["durationsMs"], meta["durationsMs"])
