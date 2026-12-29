"""Reuse completed model calls only inside the same immutable work order."""

import hashlib
import json
import shutil
from contextlib import contextmanager
from contextvars import ContextVar

import storage
from PIL import Image

_current = ContextVar("job_checkpoint", default=None)


@contextmanager
def session(root, folder, stage):
    directory = storage.product(root, str(folder.relative_to(root) / "checkpoints"))
    directory.mkdir(exist_ok=True, parents=True)
    token = _current.set((root, directory, stage))
    try:
        yield
    finally:
        _current.reset(token)


def obtain(folder, model, settings, refs, generate, video=False):
    current = _current.get()
    if not current:
        return generate()
    root, directory, stage = current
    digest = hashlib.sha256(json.dumps([model, settings], sort_keys=True).encode())
    for path in [folder / "prompt.txt", *refs]:
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    uid = digest.hexdigest()
    info = directory / (uid + ".json")
    output = directory / (uid + (".mp4" if video else ".source.png"))
    thumb = directory / (uid + ".png")
    label = "视频" if video else "绘制结果"
    if info.exists() and output.exists():
        cached = json.loads(info.read_text("utf8"))
        if checksum(output) == cached["digest"]:
            stage("复用已完成的" + label, "" if video else uid)
            return output, cached["receipt"]
    path, receipt = generate()
    if not video:
        with Image.open(path) as src:
            src.thumbnail((640, 640))
            src.save(thumb)
        storage.publish(root, thumb)
    shutil.copyfile(path, output)
    storage.publish(root, output)
    tmp = info.with_suffix(".tmp")
    tmp.write_text(json.dumps({"digest": checksum(output), "receipt": receipt}), "utf8")
    tmp.replace(info)
    storage.publish(root, info)
    stage(label + "已保存", "" if video else uid)
    return path, receipt


def packed(root, folder, stage):
    """A completed local deliverable survives a failed upload or database write."""
    pointer = folder / "packed.json"
    if not pointer.is_file():
        return None
    try:
        record = json.loads(pointer.read_text("utf8"))
        directory = folder / record["attempt"] / "deliver"
        if not directory.resolve().is_relative_to(folder.resolve()):
            return None
        for name, digest in record["files"].items():
            if checksum(directory / name) != digest:
                return None
        manifest = json.loads((directory / "asset.json").read_text("utf8"))
        with Image.open(directory / "asset.png") as sheet:
            result = sheet.convert("RGBA"), manifest["cols"], manifest["rows"], manifest["count"]
    except (ValueError, KeyError, OSError):
        return None
    stage("复用已完成的资源包")
    return result, manifest["source"], str(directory.relative_to(root))


def remember(directory):
    files = {}
    for path in directory.rglob("*"):
        if path.is_file():
            files[str(path.relative_to(directory))] = checksum(path)
    tmp = directory.parent / "packed.tmp"
    tmp.write_text(json.dumps({"attempt": directory.parent.name, "files": files}), "utf8")
    tmp.replace(directory.parent.parent / "packed.json")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def preview(root, folder, stage, image):
    thumb = image.copy()
    thumb.thumbnail((640, 640))
    token = hashlib.sha256(thumb.tobytes()).hexdigest()
    path = folder / "checkpoints" / (token + ".png")
    thumb.save(path)
    storage.publish(root, path)
    stage("成品预览", token)
