"""Export a project selection, always using the exact requested asset versions."""

import json
import plistlib
import subprocess
import tempfile
import zipfile
from pathlib import Path

import media
import playmix
import production
import storage
import timing
from PIL import Image


def write_json(z, name, body):
    z.writestr(name, json.dumps(body, ensure_ascii=False, indent=2))


def cocos(info):
    frames = {}
    for f in info["frames"]:
        w, h = f["w"], f["h"]
        frames[f["name"] + ".png"] = {
            "frame": "{{%d,%d},{%d,%d}}" % (f["x"], f["y"], w, h),
            "offset": "{0,0}",
            "rotated": False,
            "sourceColorRect": "{{0,0},{%d,%d}}" % (w, h),
            "sourceSize": "{%d,%d}" % (w, h),
        }
    return plistlib.dumps(
        {
            "frames": frames,
            "metadata": {
                "format": 2,
                "textureFileName": "sheet.png",
                "realTextureFileName": "sheet.png",
                "size": "{%d,%d}" % (info["width"], info["height"]),
            },
        }
    )


def godot(info):
    lines = [
        '[gd_resource type="SpriteFrames" load_steps=%d format=3]' % (info["count"] + 2),
        '[ext_resource type="Texture2D" path="sheet.png" id="1"]',
    ]
    seq = []
    for i, f in enumerate(info["frames"]):
        lines.extend(
            [
                '[sub_resource type="AtlasTexture" id="frame_%d"]' % i,
                'atlas = ExtResource("1")',
                "region = Rect2(%d, %d, %d, %d)" % (f["x"], f["y"], f["w"], f["h"]),
            ]
        )
    for i in info["sequence"]:
        duration = info["frames"][i]["durationMs"] * info["fps"] / 1000
        seq.append('{"duration":%s,"texture":SubResource("frame_%d")}' % (duration, i))
    lines.extend(
        [
            "[resource]",
            'animations = [{"frames":['
            + ",".join(seq)
            + '],"loop":%s,"name":&"default","speed":%s}]' % (json.dumps(info["loop"]), info["fps"]),
        ]
    )
    return "\n\n".join(lines) + "\n"


def mp4(frames, track):
    with tempfile.TemporaryDirectory() as tmp:
        for i, frame in enumerate(frames):
            matte = Image.new("RGB", frame.size, "#323640")
            matte.paste(frame, mask=frame.getchannel("A"))
            matte.save(Path(tmp) / f"{i:03}.png")
        lines = []
        for i in timing.sequence(track):
            lines.extend(
                [
                    f"file '{i:03}.png'",
                    "option framerate 1000",
                    f"duration {track['durationsMs'][i] / 1000:.3f}",
                ]
            )
        lines.extend([f"file '{i:03}.png'", "option framerate 1000"])
        (Path(tmp) / "frames.txt").write_text("\n".join(lines) + "\n")
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    "frames.txt",
                    "-fps_mode",
                    "vfr",
                    "-an",
                    "-vf",
                    "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    "preview.mp4",
                ],
                cwd=tmp,
                capture_output=True,
                check=True,
                timeout=90,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("MP4 导出失败，请检查 FFmpeg 和 H.264 编码器") from exc
        return (Path(tmp) / "preview.mp4").read_bytes()


def selection(conn, root, project, ids, preset, stream):
    rows = [production.asset_row(conn, project, uid) for uid in dict.fromkeys(ids)]
    if sum(a["width"] * a["height"] for a in rows) > 134217728:
        raise ValueError("本次导出图片总面积过大，请分批导出")
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        if preset == "playmix":
            doc = playmix.manifest(conn, root, project)
            doc["assets"] = [r for r in doc["assets"] if r["id"] in ids]
            if len(doc["assets"]) != len(rows):
                raise ValueError("PlayMix 仅可交付每项素材最近确认采用的版本，请重新选择")
            for row in doc["assets"]:
                uid = row["id"]
                row["file"] = uid + ".png"
                z.write(storage.cached(root, root / row["file"]), row["file"])
                if row.get("directions"):
                    folder = playmix.direction_folder(conn, root, project, uid)
                    row["set"] = uid + "/set.json"
                    for name in row["directions"]:
                        z.write(storage.cached(root, folder / name), uid + "/" + name)
            write_json(z, "index.json", doc)
            return
        index = []
        if preset == "unity":
            z.write(Path(__file__).with_name("GameArtImport.cs"), "Editor/GameArtImport.cs")
            z.writestr(
                "README.txt",
                "将解压目录放入 Assets，选中一个或多个 atlas.json，执行 Assets > GameArt > Import Selected。需安装 2D Sprite。",
            )
        for a in rows:
            path = storage.cached(root, root / (a["id"] + ".png"))
            info = {
                k: a[k]
                for k in (
                    "id",
                    "family",
                    "name",
                    "version",
                    "kind",
                    "width",
                    "height",
                    "cols",
                    "rows",
                    "count",
                    "fps",
                )
            }
            prefix = a["kind"] + "-" + a["id"][:12] + f"-v{a['version']}/"
            track = timing.normalize(a["timing"], a["count"], a["fps"])
            info.update(timing=track, sequence=timing.sequence(track), loop=track["policy"] != "oneshot")
            index.append({"path": prefix, **info})
            z.write(path, prefix + "sheet.png")
            w, h = a["width"] // a["cols"], a["height"] // a["rows"]
            info["image"] = "sheet.png"
            info["frames"] = [
                {
                    "name": f"sprite_{i:03}",
                    "x": i % a["cols"] * w,
                    "y": i // a["cols"] * h,
                    "w": w,
                    "h": h,
                    "durationMs": track["durationsMs"][i],
                }
                for i in range(a["count"])
            ]
            write_json(z, prefix + "atlas.json", info)
            if preset == "godot":
                z.writestr(prefix + "frames.tres", godot(info))
            if preset == "cocos":
                z.writestr(prefix + "sheet.plist", cocos(info))
            if preset in ("preview", "art", "generic"):
                im = media.read(path.read_bytes())
                frames = media.slices(im, a["cols"], a["rows"], a["count"])
                if preset == "preview" and len(frames) > 1:
                    z.writestr(prefix + "preview.gif", media.export(im, {**info, "op": "gif"})[0])
                    z.writestr(prefix + "preview.mp4", mp4(frames, track))
                if preset == "art":
                    for i, frame in enumerate(frames):
                        z.writestr(prefix + f"frames/{i:03}.png", media.png(frame))
        write_json(z, "collection.json", {"project": project, "preset": preset, "assets": index})
