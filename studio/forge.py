"""Explicit adapters to the repository's Forge tools. No provider fallback."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = Path.home() / ".codex/venvs/agent-sprite-forge/bin/forge-python"
SKILLS = ROOT / "skills"
IMAGE_MODEL = "codex-image_gen"
MOTION_MODE = "sprite"
OMNI = "gemini/gemini-omni-1.2-flash"
MAP = "generate2dmap"
VIDEO = "video2dsprite"

sys.path.insert(0, str(SKILLS / "generate2dmedia/scripts"))
import media_providers as native_models


def model_policy(provider, model, record):
    problem, warning = native_models.retirement(provider, model)
    supported = record["kind"] == "image" or record.get("video", {}).get("i2v", False)
    if problem or warning:
        row = next(
            r
            for r in native_models.capabilities()["retired"]
            if (r["provider"], r["model"]) == (provider, model)
        )
        note = "已停用" if problem else row["shutdown"] + " 停用"
        if row.get("use"):
            note += "，建议 " + row["use"]
        return supported and not problem, note
    return supported, "" if supported else "不支持图生视频"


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
    qc = (
        name in ("sheet_qc", "snap_prop_sheet", "top_down", "validate_chunks", "build_scene_preview")
        and result.returncode == 4
    )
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


def model_catalog(connected, providers=None):
    """Only administrator-configured providers can be selected."""
    providers = providers or {}
    registry = native_models.capabilities()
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
    for provider, entry in registry["providers"].items():
        for key, record in entry["models"].items():
            if record["kind"] not in ("image", "video"):
                continue
            info = providers.get(provider, {})
            supported, note = model_policy(provider, key, record)
            enabled = supported and info.get("enabled", False)
            models.append(
                {
                    "id": provider + "/" + key,
                    "provider": entry["label"],
                    "kind": record["kind"],
                    "label": key,
                    "enabled": enabled,
                    "providerId": provider,
                    "notice": note or ("仅限本次选择" if provider + "/" + key == OMNI else ""),
                    "editOnly": record["kind"] == "image" and not record["image"]["generate"],
                    "reason": "不可用"
                    if not supported
                    else (
                        "付费 · 仅参考图编辑"
                        if record["kind"] == "image" and not record["image"]["generate"]
                        else "付费 · 已配置，未验证在线权限"
                    )
                    if enabled
                    else "未配置 API Key"
                    if not info.get("configured")
                    else "请求上限已用完"
                    if not info["remaining"]
                    else "当前角色不可使用",
                }
            )
    return models


def check_models(image, video):
    import providers

    providers.validate(image, video)


def image(folder, size, references):
    """Codex route only. A failure must never trigger a paid fallback."""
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
