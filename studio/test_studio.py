import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import media
import server
from PIL import Image
from test_platform import sandbox


class MediaTests(unittest.TestCase):
    def test_detect_and_export(self):
        sheet = media.read((media.ROOT / "studio/public/art/jump.webp").read_bytes())
        self.assertEqual(media.detect_grid(sheet), (3, 2, 6))
        spec = {"cols": 3, "rows": 2, "count": 6, "fps": 6, "op": "zip"}
        data, mime = media.export(sheet, spec)
        self.assertEqual(mime, "application/zip")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = json.loads(archive.read("atlas.json"))
            self.assertEqual(info["frames"]["frames/005.png"]["x"], 1024)
            frame = media.read(archive.read("frames/005.png"))
            self.assertEqual(frame.size, (512, 512))
        data, mime = media.export(sheet, {**spec, "op": "gif"})
        with Image.open(io.BytesIO(data)) as im:
            self.assertEqual(im.n_frames, 6)
            self.assertEqual(im.convert("RGBA").getpixel((0, 0))[3], 0)

    def test_packing_and_cutout(self):
        im = Image.new("RGBA", (12, 14), "white")
        im.paste("red", (2, 1, 10, 13))
        im.paste("white", (4, 4, 6, 6))
        crop = media.process(im, {"cutout": True, "trim": True, "scale": 200})
        self.assertEqual(crop.size, (16, 24))
        self.assertEqual(crop.getpixel((5, 7))[3], 255)
        atlas, *grid = media.pack([im, crop, im], 2)
        self.assertEqual(grid, [2, 2, 3])
        self.assertEqual(atlas.size, (32, 48))
        with self.assertRaises(ValueError):
            media.grid({"cols": 99}, im)
        with self.assertRaises(ValueError):
            media.read(b"bad image")

    def test_clip(self):
        raw = (media.ROOT / "src/video2dsprite-ryo/run-6s.mp4").read_bytes()
        im, cols, _rows, count = media.clip(raw, 6)
        self.assertEqual(count, 36)
        self.assertEqual(im.width // cols, 384)


class StoreTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        original = server.DATA
        self.addCleanup(setattr, server, "DATA", original)
        server.DATA = Path(temp.name)
        server.setup()

    def test_history(self):
        data = {
            "name": "样本",
            "source": server.as_url(media.png(Image.new("RGBA", (8, 8), "red"))),
            "kind": "item",
        }
        with server.db() as db:
            uid = server.change(db, "save", data)["id"]
        with server.db() as db:
            server.change(db, "star", {"family": uid})
        with server.db() as db:
            server.change(db, "save", {**data, "family": uid})
        with server.db() as db:
            versions = db.exec_driver_sql(
                "SELECT version,star FROM assets WHERE family=? ORDER BY version", (uid,)
            )
            self.assertEqual([tuple(v) for v in versions], [(1, 1), (2, 1)])

    @patch("server.logged_in", return_value=True)
    def test_batch_queue(self, login):
        item = {"kind": "ui", "size": "1024x1024", "prompt": "星星按钮"}
        with server.db() as db:
            ids = server.enqueue(db, {"items": [item, {**item, "kind": "character"}]})["ids"]
            server.change(db, "cancel", {"id": ids[0]})
            self.assertEqual(
                db.exec_driver_sql("SELECT COUNT(*) FROM jobs WHERE status='queued'").fetchone()[0], 1
            )
            with self.assertRaises(ValueError):
                server.enqueue(db, {"items": [{**item, "kind": "animation"}]})
        with patch("media.subprocess.run") as runner:
            runner.return_value.returncode = 1
            runner.return_value.stderr = "no quota"
            with self.assertRaises(ValueError):
                media.generate(dict(item, style="像素", view="正面"), server.DATA / ids[1])
            args = runner.call_args.args[0]
            self.assertTrue(args[0].endswith("/forge-python"))
            self.assertEqual(args[args.index("--route") + 1], "codex-cli")


if __name__ == "__main__":
    unittest.main()
