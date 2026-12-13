"""Explicit adapters to the repository's Forge tools. No provider fallback."""

import json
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
    program = SKILLS / skill / "scripts" / (name + ".py")
    try:
        result = subprocess.run(
            [str(LAUNCHER), str(program), *map(str, args)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{name} 处理超时") from exc
    if result.returncode:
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
