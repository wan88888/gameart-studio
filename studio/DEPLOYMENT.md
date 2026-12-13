# GameArt Studio 部署和迁移

## 运行方式

| 用途 | 启动入口 | 默认数据与队列 | 图片生成 |
| --- | --- | --- | --- |
| Mac 本机 | 双击 `启动美术工作台.command` | SQLite、本地文件、单工作线程 | 本机 ChatGPT 登录的 Codex CLI |
| Mac 团队 | 设置团队环境变量再执行 `npm start` | 可继续使用相同的本机组件 | 共用主机已授权的 Codex CLI |
| Docker Compose | API 和独立 Worker，端口 8766 | PostgreSQL、Redis + Celery、命名卷 | 默认无 Codex 登录，保留本地工具、地图和程序化特效 |

React 19、TypeScript、Vite 和 Tailwind CSS 与原 CSS 一起构建，PixiJS 只在动画预览时加载。Python 端用 FastAPI、SQLAlchemy Core 和 Alembic。图像和视频工具仍由项目中的 Forge 脚本、Pillow、NumPy、SciPy、OpenCV、FFmpeg 和 Node 提供。

本机默认地址为 <http://127.0.0.1:8765>。只访问本机时无需运行任何容器。先完成 [本机依赖安装](README.md#开发与验证)。不要把免登录模式转发到其他机器。团队服务默认也只发布到本机，如需内网访问，配置带 HTTPS 和 WebSocket 转发的入口，保留 Host，设置 `STUDIO_HOSTS` 为实际域名及非标准端口，多个以逗号分隔。不要暴露 PostgreSQL 和 Redis 端口。

## Mac 团队模式

在项目目录执行，先停止使用同一份数据的本机服务。首次启动时为 admin 设置 12 至 256 位密码。后续启动读取数据库中的密码。不要把密码或连接串写入代码库。

```bash
export STUDIO_TEAM=1
read -rs -p '首次管理员密码 ' STUDIO_ADMIN_PASSWORD
export STUDIO_ADMIN_PASSWORD
npm start
```

用 admin 登录，从右上角「工作区管理 → 成员」创建账号或修改角色。变更角色会使该用户已有会话失效。

| 角色 | 能力 |
| --- | --- |
| 只读成员 | 查看项目、下载、预览、临时处理和导出 |
| 创作者 | 另可创建项目、提交或取消任务、保存、收藏、审核和恢复素材 |
| 管理员 | 另可管理成员与模型默认配置 |

保持 `STUDIO_TEAM=1`，不要在团队数据上使用本机免登录模式。建议不同工作区配置独立的 `STUDIO_DATA` 目录。没有独立的成员项目白名单。

## 容器模式

准备独立凭据文件。以下命令只在文件不存在时创建，数据库密码使用十六进制，避免连接串特殊字符。将生成的管理员密码存入自己的密码管理器。

```sh
umask 077
if [ ! -e .env.studio ]; then
  printf 'POSTGRES_PASSWORD=%s\nSTUDIO_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > .env.studio
fi
docker compose --env-file .env.studio up -d --build --wait
docker compose --env-file .env.studio ps
```

打开 <http://127.0.0.1:8766>，使用 admin 和文件中的 STUDIO_ADMIN_PASSWORD 登录。停止时执行 `docker compose --env-file .env.studio down`，保留命名卷。不要添加删除卷的参数。备份需要一起保存数据库、文件卷与凭据文件。

容器不导入宿主机的 ChatGPT 凭据。需要使用 Codex 生图时请选择上面的 Mac 启动方式。所有模式均禁止付费模型和自动切换提供方。只使用一个串行生成 Worker，避免重复消耗订阅。运行时调用原始技能脚本始终通过 `forge-python`。

## 独立配置与数据迁移

- 默认数据库位于 `outputs/workbench/studio.sqlite`。启动时 Alembic 自动识别旧表，将旧数据归入默认项目。操作前停服并备份整个目录和 `.forge/`。
- `STUDIO_DATABASE_URL` 支持 `postgresql+psycopg://...`。迁到空 PostgreSQL 库时，先在原 SQLite 模式完成升级，等待所有任务结束并停服。设置目标连接串、保持相同的 `STUDIO_DATA`，再运行以下命令。迁移事务核对各表数量，目标库有业务数据时停止。原 SQLite 保留，会话令牌不迁移。换主机还要复制完整工作目录。

```sh
"$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" studio/transfer.py
```

- 配置 `STUDIO_REDIS_URL` 时服务会通过 Redis 通知 Celery。先启动 API，再从项目根目录用下面的命令启动一个独立 Worker。进程必须使用相同数据库、工作目录和存储配置。生成任务持久化在数据库中，Redis 只传递唤醒信号。服务中断后，已开始的任务需人工重试。

```sh
(cd studio && "$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" -m celery -A worker:app worker --pool solo --concurrency 1)
```

- 默认只写本地。设置 `STUDIO_S3_BUCKET` 后，新输入、素材、缩略图与交付包将写入指定私有桶的 `studio/` 前缀。每个部署使用独立桶。可选 `STUDIO_S3_ENDPOINT` 指向 S3 兼容服务。宿主机使用 boto3 标准凭据，Compose 使用 `STUDIO_S3_ACCESS_KEY`、`STUDIO_S3_SECRET_KEY` 和 `STUDIO_S3_REGION`。启用前确认允许上传相关文件。缺少的缓存文件按需下载。历史文件不会自动上传，数据库与 Forge 中间文件仍需本地备份。
- `STUDIO_BIND` 默认为 `127.0.0.1`。使用非回环监听地址要求团队模式。默认 HTTP 端口由 `STUDIO_PORT` 控制。

## 调用开放 API

从 `/docs` 查看交互式文档，`/openapi.json` 提供机器可读的接口定义。团队模式使用 `POST /api/login` 提交 JSON 对象，包含 name 和 password。浏览器使用 HttpOnly 会话，集成端可读取 access_token，在后续请求中发送 `Authorization: Bearer <token>`。会话有效期 12 小时。退出使用 `POST /api/logout` 并发送空对象。认证令牌与任何模型密钥相互独立。

以下为可在本机验证的程序化粒子请求，无需使用模型额度。用响应中的 ids 查询进度。其他项目须在提交、查询和下载时都带上 `?project=<项目 ID>`。

```sh
curl -fsS http://127.0.0.1:8765/api/generate \
  -H 'Content-Type: application/json' \
  -d '{"items":[{"kind":"effect","mode":"fx","view":"爆炸特效","size":"1024x1024"}]}'
```

| 方法与路径 | 用途 |
| --- | --- |
| GET /api/state | 当前项目素材、回收站、任务和项目列表 |
| GET /api/jobs/{id} | 单任务阶段、状态、质检状态、关联素材 |
| GET /api/workflow/{id} | 生产记录、质检详情与审核 |
| GET /api/bundle/{id} | 单任务 ZIP |
| GET /api/collection/{batch} | 批量 ZIP |
| GET /api/file/{asset}.png | 原始图片 |
| WebSocket /api/events | 使用浏览器会话接收 revision 变化，然后读取状态 |

开放接口可供 PlayMix 等调用端对接。本仓库不包含 PlayMix 客户端。
