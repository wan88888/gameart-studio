"""Explicit adapters to the repository's Forge tools. No provider fallback."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = Path.home() / ".codex/venvs/agent-sprite-forge/bin/forge-python"
SKILLS = ROOT / "skills"
IMAGE_MODEL = "codex-image_gen"
MOTION_MODE = "sprite"
MAP = "generate2dmap"
VIDEO = "video2dsprite"


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    return path


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def run(skill, name, *args, timeout=150):
    from workflows import record

    program = SKILLS / skill / "scripts" / (name + ".py")
    try:
        result = subprocess.run(
            [str(LAUNCHER), str(program), *map(str, args)],
            cwd=ROOT,
            env={k: v for k, v in os.environ.items() if not k.startswith(("STUDIO_", "AWS_", "POSTGRES_"))},
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{name} 处理超时") from exc
    qc = name == "sheet_qc" and result.returncode == 4
    record(
        skill,
        name + ".py",
        args[0] if args and not str(args[0]).startswith("-") and isinstance(args[0], str) else "",
        "review" if qc else "ok",
    )
    if result.returncode and not qc:
        reason = (result.stderr or result.stdout).strip().replace(str(ROOT), "项目目录")
        raise ValueError(f"{name} 未完成，{reason[-430:]}")
    return result.stdout.strip()


def model_catalog(connected):
    """Advertise the repository catalog. Only the approved transport is executable."""
    registry = load(SKILLS / "generate2dmedia/references/capabilities.json")
    models = [
        {
            "id": IMAGE_MODEL,
            "provider": "Codex CLI",
            "kind": "image",
            "label": "Codex · image_gen",
            "enabled": connected,
            "reason": "已通过 ChatGPT 登录" if connected else "需登录 ChatGPT",
        }
    ]
    retired = {(item["provider"], item["model"]) for item in registry.get("retired", [])}
    for provider, entry in registry["providers"].items():
        for key, record in entry["models"].items():
            if (provider, key) in retired or record["kind"] not in ("image", "video"):
                continue
            models.append(
                {
                    "id": provider + "/" + key,
                    "provider": entry["label"],
                    "kind": record["kind"],
                    "label": key,
                    "enabled": False,
                    "reason": "未授权 · 付费 API 已禁用",
                }
            )
    return models


def check_models(image, video):
    if image != IMAGE_MODEL:
        raise ValueError("当前只允许使用已通过 ChatGPT 登录的 Codex 图片模型")
    if video != MOTION_MODE:
        raise ValueError("没有获授权的视频生成模型，请使用图片序列或导入本地视频")


def image(folder, size, references):
    """The sole allowed generation boundary. No auto route, retries or paid transports."""
    argv = [
        "image",
        "--route",
        "codex-cli",
        "--prompt-file",
        folder / "prompt.txt",
        "--out-dir",
        folder / "result",
        "--size",
        size,
        "--timeout",
        600,
    ]
    for path in references:
        argv += ["--reference", path]
    raw = run("generate2dmedia", "route_media", *argv, timeout=680)
    receipt = json.loads(raw.splitlines()[-1])
    if (
        receipt.get("status") != "ok"
        or receipt.get("route") != "local:codex-cli"
        or receipt.get("kind") != "image"
        or receipt.get("model") != IMAGE_MODEL
        or receipt.get("estimateUsd") != 0
    ):
        raise ValueError("未取得 Codex 图像")
    result = Path(receipt["artifact"]).resolve()
    if not result.is_relative_to((folder / "result").resolve()):
        raise ValueError("图像路径不在本次任务内")
    if not result.is_file() or hashlib.sha256(result.read_bytes()).hexdigest() != receipt.get("sha256"):
        raise ValueError("图像与 Codex 回执不匹配")
    return result, {k: receipt.get(k) for k in ("route", "kind", "model", "sha256", "estimateUsd")}
