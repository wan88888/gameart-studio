#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS:/opt/homebrew/bin:/usr/local/bin:$PATH"
if curl -fsS --max-time 2 http://127.0.0.1:8765/api/health 2>/dev/null | grep -q '"ok"'; then
  open http://127.0.0.1:8765
  exit
fi
if [[ ! -x "$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" ]]; then
  echo "未找到 Forge 专用环境，请参阅 studio/README.md"
  exit 1
fi
launcher="$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python"
if ! "$launcher" -c 'import fastapi, sqlalchemy, alembic, uvicorn, cv2, websockets, resvg_py, cryptography, openpyxl, defusedxml' 2>/dev/null; then
  echo "正在安装美术工作台依赖"
  uv pip install --python "$HOME/.codex/venvs/agent-sprite-forge/bin/python" -r studio/requirements.txt -r requirements-codeart.txt
fi
if [[ ! -f studio/dist/index.html ]] || [[ -n "$(find studio/ui studio/public studio/index.html vite.config.ts package-lock.json -newer studio/dist/index.html -print -quit)" ]]; then
  if [[ -s "$HOME/.nvm/nvm.sh" ]]; then
    set +u
    . "$HOME/.nvm/nvm.sh" --no-use
    nvm use --silent node
    set -u
  fi
  if [[ ! -x node_modules/.bin/vite || ! -d node_modules/pixi.js || ! -d node_modules/@tailwindcss/vite || ! -d node_modules/swagger-ui-dist ]]; then npm ci; fi
  npm run build
fi
echo "请保留此窗口。按 Control+C 停止服务。"
STUDIO_OPEN=1 exec bash studio/serve.sh
