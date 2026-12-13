#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
export PATH="/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS:$PATH"
exec "$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" studio/webapp.py "$@"
