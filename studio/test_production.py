"""Integration tests for Forge outputs. No model requests."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import forge
import jobs
import media
import server
import world
from PIL import Image


class ProductionTests(unittest.TestCase):
    def setUp(self):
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
                conn.execute("SELECT stage FROM jobs WHERE id=?", (child,)).fetchone()[0], "blocked"
            )
            with self.assertRaises(ValueError):
                jobs.archive(conn, server.DATA, group["batch"], True, io.BytesIO())
            server.change(conn, "retry", {"id": parent})

        def render(spec, folder):
            if spec["kind"] == "character":
                return Image.new("RGBA", (64, 64), "blue"), 1, 1, 1
            self.assertEqual(
                media.read((folder / "reference.png").read_bytes()).getpixel((1, 1)), (0, 0, 255, 255)
            )
            return media.read((forge.ROOT / "studio/public/art/jump.webp").read_bytes()), 3, 2, 6

        with patch("media.generate", side_effect=render):
            for _ in range(2):
                self.assertTrue(server.process_next())
        stream = io.BytesIO()
        with server.db() as conn:
            jobs.archive(conn, server.DATA, group["batch"], True, stream)
        with ZipFile(stream) as z:
            self.assertEqual(json.loads(z.read("collection.json"))[1]["parent"], parent)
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
            row = conn.execute("SELECT * FROM jobs").fetchone()
        self.assertEqual(row["status"], "done", row["error"])
        engine = server.DATA / row["product"] / "engine"
        self.assertTrue(forge.load(engine / "animation.json")["loop"])
        self.assertTrue((engine / "run.webm").exists())
