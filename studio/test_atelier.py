"""Exercise Studio's queue with real local Forge tools and offline painting fixtures."""

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import atelier
import forge
import media
import server
import sync_playmix
import webapp
from fastapi.testclient import TestClient
from PIL import Image, ImageChops, ImageDraw
from test_platform import sandbox


def sprite():
    im = Image.new("RGBA", (32, 48))
    d = ImageDraw.Draw(im)
    d.rectangle((7, 2, 25, 16), "#dfbb78")
    d.rectangle((10, 7, 12, 9), "black")
    d.rectangle((19, 7, 21, 9), "black")
    d.rectangle((7, 17, 25, 32), "#2288cc")
    for x in [8, 18]:
        d.rectangle((x, 33, x + 6, 45), "#564328")
    return im


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        sandbox(self)
        root = forge.ROOT / "outputs"
        root.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=root)))
        self.enterContext(patch.object(server, "DATA", self.root))
        self.enterContext(patch.object(webapp.app.state, "run_worker", False))
        self.enterContext(patch("server.logged_in", return_value=False))
        self.enterContext(patch("forge.image", side_effect=AssertionError("no Codex calls")))
        self.enterContext(patch("providers.route", side_effect=AssertionError("no network")))
        server.setup()
        self.api = self.enterContext(TestClient(webapp.app, base_url=f"http://127.0.0.1:{server.PORT}"))

    def submit(self, tool, im=None, prompt="", project="default", **params):
        item = {
            "kind": atelier.KINDS[tool],
            "size": "1536x1024",
            "mode": "atelier",
            "name": tool,
            "prompt": prompt,
            "recipe": {"tool": tool, **params},
        }
        return self.api.post(
            "/api/generate?project=" + project,
            json={"items": [item], "reference": server.as_url(media.png(im)) if im else ""},
        )

    def make(self, tool, *args, **kw):
        result = self.submit(tool, *args, **kw)
        self.assertEqual(result.status_code, 200, result.text)
        uid = result.json()["ids"][0]
        server.process_next()
        job = self.api.get("/api/jobs/" + uid).json()
        self.assertEqual(job["status"], "done", job)
        self.assertFalse(job["paid"])
        self.assertEqual(job["tool"], tool)
        return uid, next((self.root / uid).glob("*/deliver"))

    def test_world(self):
        uid, folder = self.make("directions")
        self.assertEqual(forge.load(folder / "asset.json")["count"], 32)
        self.assertEqual(self.api.get("/api/preview/" + uid).status_code, 200)
        asset = self.api.get("/api/jobs/" + uid).json()["asset"]
        token = self.api.post("/api/integrations/playmix", json={"enable": True}).json()["token"]
        endpoint = f"/api/playmix/default/directions/{asset}/"
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(self.api.get(endpoint + "set.json", headers=headers).status_code, 404)
        self.assertEqual(
            self.api.post("/api/feedback/" + asset, json={"action": "accepted"}).status_code, 200
        )
        self.api.headers.update(headers)
        try:
            self.assertEqual(self.api.get(endpoint + "index.html").status_code, 404)
            self.assertEqual(sync_playmix.sync(self.api, "default", self.root), 1)
            self.assertEqual(sync_playmix.sync(self.api, "default", self.root), 0)
            folder = self.root / "GameArtStudio/default" / asset
            self.assertTrue((folder / "walk_normal.png").is_file())
            self.assertEqual(forge.load(folder / "set.json")["moves"]["walk"]["columns"], 4)
        finally:
            del self.api.headers["Authorization"]
        ground = Image.new("RGB", (480, 320), "#449955")
        project = self.api.post("/api/projects", json={"name": "B"}).json()["id"]
        self.assertEqual(self.submit("world", ground, source=uid, project=project).status_code, 400)
        scene, path = self.make("world", ground, source=uid, terrain="s" + "." * 31 + "xx" + "." * 61 + "e")
        self.assertTrue((path / "bundle").is_dir())
        self.assertIn("sandbox", self.api.get("/api/preview/" + scene).headers["content-security-policy"])

        scene, path = self.make(
            "world",
            ground,
            source=uid,
            terrain="s" + "." * 31 + "ww" + "." * 61 + "e",
            speed=1.4,
            flow="south",
            smooth=True,
            split=2,
        )
        record = forge.load(path / "world/world-map.json")["water"]
        self.assertTrue(record["smooth"])
        self.assertEqual(record["speed"], 1.4)
        self.assertEqual(len(forge.load(path / "rooms/rooms.json")["chunks"]), 4)
        self.assertTrue((path / "rooms/quality/chunk-debug.png").is_file())
        self.assertNotEqual(forge.load(path / "rooms/quality/chunk-report.json")["qa"]["status"], "fail")

    def test_turn(self):
        uid, folder = self.make("turn", angles=8)
        self.assertEqual(forge.load(folder / "asset.json")["count"], 8)
        bundle = zipfile.ZipFile(io.BytesIO(self.api.get("/api/bundle/" + uid).content))
        for path in ["turn/normal.png", "slices/slices.png", "preview/preview.html", "turn/clips.json"]:
            self.assertIn(path, bundle.namelist())

    def test_pixels(self):
        _, folder = self.make("edit", sprite(), dots=[[1, 1, "#ff7722"], [8, 8, "erase"]])
        im = atelier.raster(folder / "asset.png")
        self.assertEqual(im.getpixel((1, 1)), (255, 119, 34, 255))
        self.assertEqual(im.getpixel((8, 8))[3], 0)
        self.assertEqual(self.submit("edit", sprite(), dots=[[32, 1, "erase"]]).status_code, 400)
        self.assertEqual(self.submit("turn", codex=True).status_code, 400)
        self.assertEqual(self.submit("paint", sprite()).status_code, 400)
        _, folder = self.make("matte", sprite().resize((224, 336), Image.Resampling.NEAREST))
        self.assertTrue((folder / "design/sprite.png").is_file())

    def test_effect_alpha(self):
        sample = Image.new("RGBA", (1, 1), (24, 18, 8, 128))
        self.assertEqual(media.process(sample, {"unpremultiply": True}).getpixel((0, 0)), (48, 36, 16, 128))

    def test_effect_sheet(self):
        sheet = Image.new("RGBA", (64, 32))
        draw = ImageDraw.Draw(sheet)
        draw.rectangle((6, 6, 16, 16), (128, 40, 0, 128))
        draw.rectangle((36, 5, 56, 25), (255, 80, 0, 255))
        _, folder = self.make("effects", sheet, rows=1, cols=2, unpremultiply=True, ramp="#221122,#ff5000")
        self.assertEqual(atelier.raster(folder / "asset.png").getpixel((9, 9)), (255, 80, 0, 128))
        self.assertTrue((folder / "effect-qa.json").exists())

    def test_walk(self):
        im = Image.new("RGBA", (64, 48))
        im.paste(sprite())
        im.paste(sprite(), (32, 0))
        ImageDraw.Draw(im).rectangle((40, 41, 46, 45), fill=(0, 0, 0, 0))
        _, folder = self.make("walk", im)
        self.assertEqual(forge.load(folder / "asset.json")["count"], 4)

    def test_props(self):
        im = Image.new("RGB", (512, 256), "#ff00ff")
        obj = sprite().resize((128, 192), Image.Resampling.NEAREST)
        for x in (64, 320):
            im.paste(obj, (x, 32), obj)
        uid, folder = self.make("props", im, rows=1, cols=2, labels=["布偶", "木偶"])
        self.assertTrue((folder / "props/prop02.png").is_file())
        endpoint = "/api/jobs/" + uid + "/unpack"
        ids = self.api.post(endpoint, json={}).json()["ids"]
        self.assertEqual(len(ids), 2)
        self.assertEqual(self.api.post(endpoint, json={}).json()["ids"], ids)
        project = self.api.post("/api/projects", json={"name": "Second"}).json()["id"]
        self.assertEqual(self.api.post(endpoint + "?project=" + project, json={}).status_code, 404)
        self.assertEqual(len(forge.load(folder / "props/boxes.json")["items"]), 2)

    def test_painted_motion(self):
        def paint(folder, size, refs):
            if folder.name != "ask-k":
                return refs[0], {}
            sheet = Image.new("RGB", (1536, 1024), Image.open(refs[1]).getpixel((0, 0)))
            for i in range(6):
                pose = sprite().resize((160, 240), Image.Resampling.NEAREST)
                sheet.paste(pose, (130 + 512 * (i % 3), 175 + 512 * (i // 3)), pose)
            sheet.save(folder / "painting.png")
            return folder / "painting.png", {}

        with (
            patch("server.logged_in", return_value=True),
            patch("forge.image", side_effect=paint) as painter,
        ):
            uid, folder = self.make("paint", sprite(), "挥手", codex=True, height=44, poses=["挥手"] * 6)
            self.assertTrue((folder / "check/heads.png").is_file())
            _, result = self.make("refine", source=uid, codex=True, tween=True, fix="修复手腕", frame=3)
            self.assertEqual(forge.load(result / "asset.json")["count"], 12)
            self.assertEqual(painter.call_count, 4)

    def test_hand_detail(self):
        def paint(folder, size, refs):
            if folder.name != "ask-k":
                return refs[0], {}
            with Image.open(refs[1]) as pic:
                measure = pic.convert("RGB")
            bg = measure.getpixel((0, 0))
            sheet = Image.new("RGB", measure.size, bg)
            crop = measure.crop(ImageChops.difference(measure, sheet).getbbox())
            pose = crop.resize((95, 220), Image.Resampling.NEAREST)
            # Vary the silhouette so the tool sees a new drawing, not an exact repeat of the master.
            ImageDraw.Draw(pose).rectangle((0, 0, 12, 14), bg)
            for i in range(6):
                sheet.paste(pose, (140 + 512 * (i % 3), 170 + 512 * (i // 3)))
            sheet.save(folder / "painting.png")
            return folder / "painting.png", {}

        with (
            patch("server.logged_in", return_value=True),
            patch("forge.image", side_effect=paint) as painter,
        ):
            _, folder = self.make(
                "paint",
                sprite(),
                "握拳",
                codex=True,
                height=44,
                poses=["握拳"] * 6,
                hand=[0.5, 0.4, 0.78, 0.6],
                grip="a clenched fist",
            )
            self.assertEqual(painter.call_count, 3)
            self.assertTrue((folder / "motion/hands.png").is_file())

    def test_side(self):
        with (
            patch("server.logged_in", return_value=True),
            patch("forge.image", side_effect=lambda folder, size, refs: (refs[0], {})) as rendered,
        ):
            _, folder = self.make("side", sprite(), codex=True, foreground="窗台", shines="灯")
        self.assertEqual(rendered.call_count, 2)
        self.assertTrue((folder / "light.png").is_file())

    def test_styles(self):
        with (
            patch("server.logged_in", return_value=True),
            patch("forge.image", side_effect=lambda folder, size, refs: (refs[0], {})) as rendered,
        ):
            _, folder = self.make(
                "styles",
                sprite(),
                "海风穿过海岸旁的旧集市，石板路上停着木制货车和成堆的草筐。",
                codex=True,
                styles=[
                    "温暖的蜡笔画，轮廓粗细不均，暖色阳光在墙上留下柔和的影子。",
                    "日落时分的像素小镇，砖红屋顶的影子使用深蓝色，手工绘制的细密纹理。",
                    "手绘的冷色水彩图，留白较多，轮廓边缘有墨水晕染的痕迹。",
                ],
            )
        self.assertEqual(rendered.call_count, 3)
        self.assertTrue((folder / "compare.png").is_file())

    def test_idle_local_and_report(self):
        eye = {"role": "eye", "box": [0.30, 0.14, 0.42, 0.22]}
        uid, folder = self.make("idle", sprite(), height=44, idle={"regions": [eye]})
        meta = forge.load(folder / "asset.json")
        self.assertGreater(meta["count"], 1)
        self.assertEqual(sum(meta["timing"]["durationsMs"]), 2400)
        self.assertTrue((folder / "motion/moves.png").is_file())
        asset = self.api.get("/api/jobs/" + uid).json()["asset"]
        data = self.api.get("/api/assets/" + asset + "/motion")
        self.assertEqual(data.status_code, 200, data.text[:300])
        self.assertGreater(data.json()["facts"]["everMoves"], 0)
        self.assertNotEqual(self.api.get("/api/assets/" + asset + "/motion?project=other").status_code, 200)

    def test_advanced_idle(self):
        def paint(folder, size, refs):
            if not folder.name.endswith("ask-k"):
                return refs[0], {}
            sheet = Image.new("RGB", (1536, 1024), Image.open(refs[1]).getpixel((0, 0)))
            for i in range(6):
                pose = sprite().resize((160, 240 - 5 * min(i, 6 - i)), Image.Resampling.NEAREST)
                sheet.paste(pose, (130 + 512 * (i % 3), 175 + 512 * (i // 3)), pose)
            sheet.save(folder / "painting.png")
            return folder / "painting.png", {}

        with (
            patch("server.logged_in", return_value=True),
            patch("forge.image", side_effect=paint) as painter,
        ):
            _, folder = self.make(
                "idle", sprite(), codex=True, height=44, idle={"mode": "act", "act": "nod", "interval": 2}
            )
            self.assertEqual(painter.call_count, 4)
            self.assertEqual(forge.load(folder / "idle.json")["course"], ["breath", "breath", "act"])
            _, folder = self.make("idle", sprite(), codex=True, height=44, idle={"mode": "rigid"})
            self.assertEqual(forge.load(folder / "idle.json")["carry"], ["breath"])

    def test_idle_sway_and_preflight(self):
        animal = Image.new("RGBA", (60, 48))
        animal.paste(sprite())
        ImageDraw.Draw(animal).rectangle((26, 25, 55, 30), "#cc6738")
        tail = {
            "role": "tail",
            "box": [26 / 60, 24 / 48, 1, 32 / 48],
            "root": "left",
            "lag": 12,
            "swing": 3,
        }
        recipe = {"tool": "idle", "height": 44, "idle": {"regions": [tail]}}
        res = self.api.post(
            "/api/idle-parts", json={"source": server.as_url(media.png(animal)), "recipe": recipe}
        )
        self.assertEqual(res.status_code, 200, res.text[:250])
        _, folder = self.make("idle", animal, height=44, idle=recipe["idle"])
        self.assertGreater(forge.load(folder / "asset.json")["count"], 2)
        self.assertTrue((folder / "parts/ends.png").is_file())
        self.assertEqual(self.submit("idle", animal, idle={"mode": "act"}).status_code, 400)
        self.assertEqual(self.submit("idle", animal, idle={"mode": "local"}, codex=True).status_code, 400)

    def test_tall_sprite_small_motion(self):
        art = sprite().resize((128, 192), Image.Resampling.NEAREST)

        def check(folder, size, refs):
            text = (folder / "prompt.txt").read_text()
            self.assertIn("THE MOVEMENT IS SMALL", text)
            self.assertIn("two pixels", text)
            raise ValueError("stop before painting")

        spec = atelier.normalize(
            {"kind": "animation", "prompt": "breath"},
            {
                "recipe": {
                    "tool": "paint",
                    "height": 190,
                    "codex": True,
                    "small": "only two pixels",
                    "poses": ["breathe"] * 6,
                }
            },
        )
        dest = self.root / "tall"
        dest.mkdir()
        art.save(self.root / "reference.png")
        worker = atelier.Workshop(spec, self.root, dest, lambda *_: None)
        with (
            patch("forge.image", side_effect=check),
            self.assertRaisesRegex(ValueError, "stop before painting"),
        ):
            worker.paint()
