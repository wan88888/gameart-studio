FROM node:24-bookworm-slim AS frontend
WORKDIR /app
COPY package*.json ./
RUN npm ci --no-audit --no-fund
COPY tsconfig.json vite.config.ts ./
COPY studio ./studio
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/home/studio FORGE_MAX_PAID_REQUESTS=0
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates libstdc++6 \
    && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 studio
COPY requirements.txt ./
COPY studio/requirements.txt studio/
RUN pip install --no-cache-dir -r studio/requirements.txt
COPY requirements-codeart.txt ./
RUN pip install --no-cache-dir -r requirements-codeart.txt
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
COPY --from=frontend /app/studio ./studio
COPY skills ./skills
COPY shared ./shared
COPY src/v040/fox-new-sheet-4x.png src/v040/
RUN install -Dm755 studio/container-forge "$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" \
    && mkdir -p outputs .forge && chown studio:studio outputs .forge
USER studio
EXPOSE 8765
CMD ["bash","studio/serve.sh"]
