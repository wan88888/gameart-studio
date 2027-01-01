"""One explicitly selected, authorized API call. Read the secret only from the parent's pipe."""

import json
import os
import sys
from pathlib import Path


def main():
    data = json.load(sys.stdin)
    root = Path(__file__).resolve().parents[1] / "skills/generate2dmedia"
    registry = json.loads((root / "references/capabilities.json").read_text(encoding="utf8"))
    provider, model = data["model"].split("/", 1)
    entry = registry["providers"][provider]
    kind = entry["models"][model]["kind"]
    folder = Path(data["folder"]).resolve()
    args = [
        kind,
        "--route",
        provider,
        "--model",
        model,
        "--prompt-file",
        str(folder / "prompt.txt"),
        "--out-dir",
        str(folder / "result"),
        "--project-dir",
        str(folder),
        "--timeout",
        "600",
    ]
    for ref in data["refs"]:
        args.extend(["--reference", ref])
    if kind == "image":
        args.extend(["--size", data["size"]])
    else:
        if data.get("uploadUrl") and provider == "xai":
            args.extend(["--upload-url", data["uploadUrl"]])
        options = data.get("omni") or {}
        args.extend(["--duration", str(data["seconds"]), "--resolution", options.get("resolution", "720p")])
        if options.get("pin") or entry["models"][model].get("fal", {}).get("last_required"):
            args.extend(["--last-frame", data["refs"][0]])
    if data["dry"]:
        args.append("--dry-run")
    os.environ["XDG_CONFIG_HOME"] = str(folder / ".isolated-config")
    os.environ[entry["keyEnv"][0]] = data["key"]
    # This process has its own attempt ledger. All other Forge tools retain the launcher cap of zero.
    os.environ["FORGE_MAX_PAID_REQUESTS"] = "0" if data["dry"] else "1"
    sys.path.insert(0, str(root / "scripts"))
    import route_media

    return route_media.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
