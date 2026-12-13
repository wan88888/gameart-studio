"""Local Forge work files with optional S3 write-through and read-through."""

import os
import uuid
from functools import lru_cache
from pathlib import Path


@lru_cache
def client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=os.getenv("STUDIO_S3_ENDPOINT") or None,
        config=Config(s3={"addressing_style": "path"}, connect_timeout=5, retries={"max_attempts": 2}),
    )


def key(root, path):
    return "studio/" + path.resolve().relative_to(root.resolve()).as_posix()


def publish(root, path):
    bucket = os.getenv("STUDIO_S3_BUCKET")
    if not bucket:
        return
    for file in path.rglob("*") if path.is_dir() else [path]:
        if file.is_file() and not file.is_symlink():
            client().upload_file(str(file), bucket, key(root, file))


def cached(root, path):
    bucket = os.getenv("STUDIO_S3_BUCKET")
    if not path.is_file() and bucket:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            client().download_file(bucket, key(root, path), str(temp))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return path


def product(root, relative):
    folder = root / relative
    bucket = os.getenv("STUDIO_S3_BUCKET")
    if bucket and relative:
        prefix = key(root, folder) + "/"
        for page in client().get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                name = Path(obj["Key"][len(prefix) :])
                if name.is_absolute() or ".." in name.parts or not name.name:
                    raise ValueError("无效的存储路径")
                cached(root, folder / name)
    return folder
