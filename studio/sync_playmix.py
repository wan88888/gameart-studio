"""Pull approved PNGs into a managed project directory. Only index.json selects active versions."""

import argparse
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def verify_callback(secret, stamp, body, signature):
    import hmac

    if not stamp.isdigit() or abs(time.time() - int(stamp) / 1000) > 300:
        return False
    expected = hmac.new(secret.encode(), stamp.encode() + b"." + body, "sha256").hexdigest()
    return hmac.compare_digest(expected, signature)


def atomic(path, raw):
    tmp = path.with_name(uuid.uuid4().hex + ".part")
    tmp.write_bytes(raw)
    tmp.replace(path)


def sync(client, project, folder):
    if not re.fullmatch("default|[0-9a-f]{32}", project):
        raise ValueError("无效项目 ID")
    folder = folder / "GameArtStudio" / project
    folder.mkdir(parents=True, exist_ok=True)
    prefix = "/api/playmix/" + project
    response = client.get(prefix + "/manifest")
    response.raise_for_status()
    doc = response.json()
    if doc["project"] != project or doc["schema"] != "studio.playmix.v1":
        raise ValueError("资源清单不匹配")
    changes = 0
    for row in doc["assets"]:
        if not re.fullmatch("[a-f0-9]{32}", row["id"]):
            raise ValueError("无效素材 ID")
        name = row["id"] + ".png"
        dest = folder / name
        row["file"] = name
        downloads = [(dest, "/files/" + name, row["sha256"])]
        if "directions" in row:
            extra = row["directions"]
            if not isinstance(extra, dict) or set(extra) != {
                "set.json",
                "stand.png",
                "walk.png",
                "stand_normal.png",
                "walk_normal.png",
            }:
                raise ValueError("八方向文件清单无效")
            sub = folder / row["id"]
            if sub.is_symlink():
                raise ValueError("动画目录不能是符号链接")
            sub.mkdir(exist_ok=True)
            row["set"] = row["id"] + "/set.json"
            for filename, digest in extra.items():
                downloads.append((sub / filename, "/directions/" + row["id"] + "/" + filename, digest))
        updated = False
        for path, route, digest in downloads:
            if (
                path.is_file()
                and not path.is_symlink()
                and hashlib.sha256(path.read_bytes()).hexdigest() == digest
            ):
                continue
            response = client.get(prefix + route)
            response.raise_for_status()
            if hashlib.sha256(response.content).hexdigest() != digest:
                raise ValueError("素材校验失败")
            atomic(path, response.content)
            updated = True
        changes += int(updated)
    atomic(folder / "index.json", json.dumps(doc, ensure_ascii=False, indent=2).encode())
    return changes


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--interval", type=int, default=0)
    args = parser.parse_args()
    target = urlsplit(args.url)
    if target.scheme != "https" and target.hostname not in ("localhost", "127.0.0.1"):
        parser.error("远程同步要求 HTTPS")
    with httpx.Client(
        base_url=args.url, timeout=60, headers={"Authorization": "Bearer " + os.environ["PLAYMIX_TOKEN"]}
    ) as client:
        while True:
            try:
                print("已更新", sync(client, args.project, args.output), "份素材", flush=True)
            except (httpx.HTTPError, ValueError) as exc:
                if not args.interval:
                    raise
                print("同步失败，将重试", type(exc).__name__, flush=True)
            if not args.interval:
                break
            time.sleep(max(10, args.interval))
