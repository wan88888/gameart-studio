"""A grid shared by the art guide, collision, navigation, engine exports and preview."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import numpy as np
from forge import MAP, run, write
from PIL import Image, ImageOps
from sprites import forge_core

TILE = 64
COLORS = {"g": "#83b36a", "p": "#e7be82", "b": "#5f5965", "w": "#5d9fd8", "s": "#e7be82", "e": "#e7be82"}


def layout(size, cells=""):
    w, h = (int(i) // TILE for i in size.split("x"))
    if not cells:
        cells = "".join(
            "s"
            if x == 1 and y == h // 2
            else "e"
            if x == w - 2 and y == h // 2
            else "p"
            if abs(y - h // 2) < 2
            else "w"
            if (x - 0.7 * w) ** 2 + (y - h * 0.23) ** 2 < 6
            else "b"
            if x in (3, 4, 5) and y > h - 5
            else "g"
            for y in range(h)
            for x in range(w)
        )
    if (
        not isinstance(cells, str)
        or len(cells) != w * h
        or set(cells) - COLORS.keys()
        or cells.count("s") != 1
        or cells.count("e") != 1
    ):
        raise ValueError("地图尺寸不匹配，或缺少唯一的起点和终点")
    queue = deque([cells.index("s")])
    seen = set(queue)
    while queue:
        i = queue.popleft()
        x, y = i % w, i // w
        for a, b in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            n = b * w + a
            if 0 <= a < w and 0 <= b < h and n not in seen and cells[n] not in "bw":
                seen.add(n)
                queue.append(n)
    if cells.index("e") not in seen:
        raise ValueError("起点和终点无法连通，请在障碍或水域中留出通道")
    return w, h, cells


def guide(spec, folder):
    w, h, cells = layout(spec["size"], spec["cells"])
    image = Image.new("RGB", (w, h))
    for n, c in enumerate(cells):
        image.paste(COLORS[c], (n % w, n // w, n % w + 1, n // w + 1))
    image.resize((w * TILE, h * TILE), Image.Resampling.NEAREST).save(folder / "layout.png")


def repeatable(im, out):
    # Symmetric quadrants have identical border samples in both directions.
    im = ImageOps.fit(im, (512, 512), method=Image.Resampling.LANCZOS)
    half = Image.new("RGBA", (1024, 512))
    half.paste(im, (0, 0))
    half.paste(ImageOps.mirror(im), (512, 0))
    tile = Image.new("RGBA", (1024, 1024))
    tile.paste(half, (0, 0))
    tile.paste(ImageOps.flip(half), (0, 512))
    tile.save(out / "tile.png")
    # A mirror duplicates the last sample at the joint. For the engine tile,
    # reflect only the 63 interior samples and choose a natural wrap on each axis.
    patch = np.asarray(im.convert("RGB").resize((65, 65), Image.Resampling.LANCZOS))
    repeat = np.pad(patch, ((0, 63), (0, 63), (0, 0)), mode="reflect")
    for axis in (1, 0):
        for shift in range(64):
            shifted = np.roll(repeat, shift, axis=axis)
            check = shifted if axis else shifted.swapaxes(0, 1)
            if (
                forge_core.edge_seam_report(check, check, gate=1.25)["verdict"]
                not in forge_core.EDGE_SEAM_DEFECTS
            ):
                repeat = shifted
                break
    Image.fromarray(repeat).save(out / "engine-tile.png")
    run(
        MAP,
        "extract_terrain_tiles",
        "--input",
        out / "engine-tile.png",
        "--rows",
        1,
        "--cols",
        1,
        "--terrain-row",
        "ground=0",
        "--tile-size",
        128,
        "--edge-policy",
        "seamless",
        "--background-mode",
        "opaque",
        "--output-dir",
        out / "tiles",
    )
    review = Image.new("RGBA", (2048, 2048))
    for x in (0, 1024):
        for y in (0, 1024):
            review.paste(tile, (x, y))
    review.thumbnail((1024, 1024))
    review.save(out / "repeat-preview.png")
    write(out / "terrain.json", {"type": "mirror-repeat", "tile": "tile.png", "size": [1024, 1024]})
    return tile, 1, 1, 1


def build(im, spec, out):
    im.save(out.parent / "plate.png")
    run(
        MAP,
        "conform_background",
        "conform",
        "--input",
        out.parent / "plate.png",
        "--size",
        spec["size"],
        "--mode",
        "cover",
        "--output-dir",
        out / "base",
    )
    with Image.open(out / "base/background.png") as base:
        im = base.convert("RGBA")
    if spec["view"] == "无缝地形":
        return repeatable(im, out)
    if not spec.get("cells"):
        return im, 1, 1, 1
    w, h, cells = layout(spec["size"], spec["cells"])
    board = out / "map"
    board.mkdir()
    layers = []
    for label, chars in [("ground", "g"), ("paths", "pse"), ("water", "w"), ("obstacles", "b")]:
        if not set(chars).intersection(cells):
            continue
        mask = Image.new("L", (w, h))
        mask.putdata([255 if c in chars else 0 for c in cells])
        layer = Image.new("RGBA", im.size)
        layer.paste(im, (0, 0), mask.resize(im.size, Image.Resampling.NEAREST))
        layer.save(board / (label + ".png"))
        layers.append({"name": label, "kind": "image", "image": label + ".png"})
    rects = []
    for y in range(h):
        x = 0
        while x < w:
            if cells[y * w + x] not in "bw":
                x += 1
                continue
            start = x
            while x < w and cells[y * w + x] in "bw":
                x += 1
            rects.append([start * TILE, y * TILE, (x - start) * TILE, TILE])
    spawns = []
    for name, c in [("start", "s"), ("goal", "e")]:
        i = cells.index(c)
        spawns.append({"id": name, "x": (i % w) * TILE + 32, "y": (i // w) * TILE + 32})
    terrain = {
        "width": w,
        "height": h,
        "tileSize": TILE,
        "cells": cells,
        "legend": {"g": "ground", "p": "path", "s": "start", "e": "goal", "b": "obstacle", "w": "water"},
    }
    write(board / "terrain.json", terrain)
    draft = {
        "schema": "generate2dmap.map_bundle.v2",
        "id": "level",
        "tile_size": [TILE, TILE],
        "world": {"width": im.width, "height": im.height, "unit": "px"},
        "layers": layers,
        "collision": {"actorRadius": 16, "ySquash": 1.0, "rects": rects},
        "spawns": spawns[:1],
        "interactions": [{**spawns[1], "reach": 18}],
        "art_source": "existing" if spec["mode"] == "map" else "host_image",
    }
    plan = write(board / "plan.json", draft)
    bundle = board / "map-bundle.json"
    run(MAP, "map_bundle", "hash", "--bundle", plan, "--output", bundle)
    plan.unlink()
    run(MAP, "map_bundle", "validate", "--bundle", bundle, "--report", board / "validation.json")
    run(MAP, "map_nav", "check", "--bundle", bundle, "--output-dir", board / "navigation")
    # LDtk only takes one background; keep the other exports layered.
    flat = {**draft, "layers": [{"name": "base", "kind": "image", "image": "base/background.png"}]}
    ldtk = write(out / "ldtk-source.json", flat)
    # The validated bundles are read-only. Each exporter owns a separate directory.
    # Carry the workflow trace into each thread and require every export before packaging.
    exports = [
        ("build_scene_preview", "--bundle", bundle, "--output-dir", out / "preview", "--verify"),
        ("export_tiled", "export", "--bundle", bundle, "--output-dir", out / "tiled"),
        ("export_godot", "--bundle", bundle, "--output-dir", out / "godot"),
        ("export_ldtk", "--bundle", ldtk, "--output-dir", out / "ldtk"),
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [pool.submit(copy_context().run, run, MAP, *args) for args in exports]
        if spec.get("split"):
            chunks(cells, w, TILE, spec["split"], out, im)
        for task in tasks:
            task.result()
    return im, 1, 1, 1


def chunks(cells, width, tile, split, dest, image=None):
    """Carve the existing collision grid into rooms with reciprocal open spans."""
    import json
    from itertools import groupby

    height = len(cells) // width
    if split not in (2, 4) or width % split or height % split:
        raise ValueError("地图不能按此尺寸分块")
    cw, ch = width // split, height // split
    rows = [[f"r{y + 1}c{x + 1}" for x in range(split)] for y in range(split)]
    sx, sy = cells.index("s") % width, cells.index("s") // width
    plan = {
        "schema": "generate2dmap.room_chunk.v1",
        "cell": tile,
        "graph": rows,
        "chunks": [],
        "start": {
            "chunk": rows[sy // ch][sx // cw],
            "x": (sx % cw + 0.5) * tile,
            "y": (sy % ch + 0.5) * tile,
        },
    }

    def open_cell(x, y):
        return 0 <= x < width and 0 <= y < height and cells[y * width + x] not in "bwx"

    folder = dest / "rooms"
    folder.mkdir()
    for row, names in enumerate(rows):
        for col, name in enumerate(names):
            x, y = col * cw, row * ch
            grid = ["".join("." if open_cell(x + i, y + j) else "#" for i in range(cw)) for j in range(ch)]
            sockets = {}
            for side, dx, dy in (("N", 0, -1), ("S", 0, 1), ("E", 1, 0), ("W", -1, 0)):
                entries = []
                for n in range(ch if dx else cw):
                    a = x + (cw - 1 if dx > 0 else 0) + (n if dy else 0)
                    b = y + (ch - 1 if dy > 0 else 0) + (n if dx else 0)
                    entries.append(open_cell(a, b) and open_cell(a + dx, b + dy))
                offset = 0
                sockets[side] = []
                for passed, group in groupby(entries):
                    length = len(list(group)) * tile
                    if passed:
                        sockets[side].append({"offset": offset, "width": length, "material": "ground"})
                    offset += length
            plan["chunks"].append(
                {"id": name, "size": [cw * tile, ch * tile], "sockets": sockets, "grid": grid}
            )
            if image is not None:
                image.crop((x * tile, y * tile, (x + cw) * tile, (y + ch) * tile)).save(
                    folder / (name + ".png")
                )
    path = write(folder / "rooms.json", plan)
    result = run(MAP, "validate_chunks", "--chunks", path, "--output-dir", folder / "quality")
    return json.loads(result.splitlines()[-1])


def surface(ground, grid, recipe, dest):
    """Reserve blue for Forge's water mask while preserving the original plate."""
    pixels = np.asarray(ground).copy()
    mask = np.array([v == "w" for v in grid]).reshape(8, 12).repeat(40, 0).repeat(40, 1)
    blue = pixels[..., 2].astype(int) - pixels[..., :2].max(axis=2)
    # Limit key spill only around wet cells and saturated blue islands.
    from scipy.ndimage import binary_dilation

    protect = (blue > 110) | ((blue > 26) & binary_dilation(mask, iterations=2))
    pixels[..., 2][protect] -= (blue[protect] - 24).astype(np.uint8)
    pixels[mask] = (0, 0, 255)
    Image.fromarray(pixels).save(dest / "ground.png")
    # A periodic height field gives the upstream renderer a tileable brightness pattern.
    y, x = np.indices((600, 600)) * (2 * np.pi / 600)
    waves = (
        np.sin(14 * y + 2 * np.sin(4 * x)) + 0.6 * np.cos(23 * y - 5 * x) + 0.35 * np.sin(19 * x + 9 * y)
    )
    Image.fromarray(np.uint8(120 + 55 * waves)).convert("RGB").save(dest / "surface.png")
    flow = {"still": [0, 0], "east": [1, 0], "west": [-1, 0], "north": [0, -1], "south": [0, 1]}
    return {
        "pattern": "surface.png",
        "deep": ["#184563", "#3385ae", "#74c5d5", "#caf4e7"],
        "smooth": recipe.smooth,
        "overhang": 0,
        "speed": recipe.speed,
        "flow": flow[recipe.flow],
        "waves": recipe.waves,
    }
