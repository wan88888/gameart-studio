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


def xai_target():
    """A separate, short-lived PUT target per authorized xAI video request."""
    from urllib.parse import urlsplit

    bucket = os.getenv("STUDIO_S3_BUCKET")
    if not bucket:
        raise ValueError("xAI 视频直传需配置 STUDIO_S3_BUCKET")
    try:
        target = client().generate_presigned_url(
            "put_object",
            Params={"Bucket": bucket, "Key": "studio/xai/" + uuid.uuid4().hex + ".mp4"},
            ExpiresIn=900,
            HttpMethod="PUT",
        )
        parsed = urlsplit(target)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
    except Exception as e:
        raise ValueError("无法创建 xAI 直传地址，请检查 S3 的 HTTPS 端点和凭据") from e
    return target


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
