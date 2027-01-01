# GameArt Studio 部署和迁移

## 运行方式

| 用途 | 启动入口 | 默认数据与队列 | 图片生成 |
| --- | --- | --- | --- |
| Mac 本机 | 双击 `启动美术工作台.command` | SQLite、本地文件、单工作线程 | 本机 ChatGPT 登录的 Codex CLI |
| Mac 团队 | 设置团队环境变量再执行 `npm start` | 可继续使用相同的本机组件 | 共用主机已授权的 Codex CLI |
| Docker Compose | API 和独立 Worker，端口 8766 | PostgreSQL、Redis + Celery、命名卷 | 无宿主机登录，支持配置付费模型及本地处理 |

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

容器不导入宿主机的 ChatGPT 凭据。需要使用 Codex 生图时请选择上面的 Mac 启动方式。容器也可以使用管理员明确配置的付费模型，任何模式都不会自动切换供应商。只使用一个串行生成 Worker，避免重复消耗订阅。运行时调用原始技能脚本始终通过 `forge-python`。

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

## 付费模型与凭据

工作台默认走 Codex 图片生成，其他服务必须由管理员在模型管理页配置。读取仓库内的 Forge 能力目录，使用 Forge 的停用规则。已公告但未到停用日的条目显示日期和替代建议，达到停用日或被 Forge 提前移除后禁止提交。历史默认模型失效时需要手动选择新模型。OpenAI、Gemini、xAI、BytePlus 和 fal.ai 可提供图片或参考图编辑，视频由目录中的 xAI、BytePlus、fal.ai 和按次指定的 Gemini Omni 图生视频模型提供。目录描述请求形状，实际可用性取决于供应商、区域和账号。当前版本只允许目录内的固定服务商与模型，不支持任意代理地址。

- 仅在可信本机或 HTTPS 团队站点填写密钥。默认以 Fernet 加密保存于数据库。首次保存时创建权限为 0600 的 `STUDIO_DATA/.provider-master`，不随素材包或 S3 发布。该文件和数据库一起泄露仍可能导致凭据泄露。生产环境建议首次配置前通过密钥管理工具为 API 和 Worker 注入相同的 `STUDIO_KEY_SECRET`，值为 URL 安全 Base64 编码的 32 字节随机数。外部密钥优先。迁移时需保留原密钥，切换加密密钥需重新录入服务商凭据。
- 配置按整个部署共享。默认仅管理员可发起付费请求。管理员可逐个服务商授权创作者。只读成员不能提交。调用次数是手动配置的尝试上限，和美元、订阅额度、供应商余额无换算关系。变更、删除或停用配置会阻止旧授权继续用于新请求。
- 付费任务在入队时验证模型、角色与确认次数，在发出请求前再次校验并扣减一次。上限不提前锁定，并行提交时以执行时余额为准。每次付费尝试仍通过专用 forge-python 启动器，在单独进程里读取管道传入的密钥，固定单一供应商和模型，在该次任务目录使用独立 Forge 账本并限制为一次付费请求。全局启动器、Codex 及其他任务的付费上限仍为 0。不会在供应商之间自动切换。
- 使用 Gemini Omni 时，每个动画项须明确填写 `videoModel="gemini/gemini-omni-1.2-flash"`，并在顶层 `paidModels` 中逐次确认。可在该项传入 `"omni":{"seconds":4,"resolution":"720p","pin":false}`。时长为 3 至 15 整秒，可选 720p 或 1080p。设为 `pin=true` 时以原画固定尾帧，最多 10 秒。该模型不能设为全局默认，沿用 Gemini 服务商的权限和请求额度。
- 集成端调用 `POST /api/generate` 时，在请求顶层提供 `paidModels`，每次付费生成填写一个完整模型 ID，重复使用同一模型时重复填写。列表的模型及次数必须与本次任务相符。图片项通过 `imageModel` 指定模型。动画项使用 `kind=animation` 和 `mode=ai`，指定动作和 `videoModel`，使用 `sprite` 表示图片序列，其他已授权视频模型使用上传角色图或同批角色原画。已有视频本机处理仍使用 `mode=video`。单任务付费重试需再次提交对应 `paidModels`。完成后可调用 `GET /api/video/{id}` 下载无声 MP4。
- 本地预检不会验证账号权限和额度。使用供应商前请按 [团队迭代清单](ROADMAP.md) 进行小额验收。若要停用付费功能，请将默认模型改回 Codex 和图片序列，随后移除服务商密钥。

### xAI 视频直传

默认关闭。仅需自有上传地址的 xAI 团队可在 API 与 Worker 设置 `STUDIO_XAI_UPLOAD=1`，并配置可通过 HTTPS 写入的私有 S3 桶。每个 xAI 视频请求单独签发 15 分钟有效的 PUT 地址，写入 `studio/xai/` 下的随机 MP4 文件。浏览器不能指定上传地址。其他模型不会收到该地址。该选项不配置供应商密钥、不增加额度，也不自动切换模型。

直传对象和 Studio 常规交付包分别存储，请为直传前缀设置合适的清理周期。Forge 仍要求供应商返回可下载的视频 URL 和有效回执，缺失时任务会报错。先检查目标桶与服务商记录，避免重复付费。

## PlayMix 项目同步与回调

首次启动自动应用 Alembic `0004_production`，保留旧任务的审核记录。升级前备份工作区与密钥。同步默认关闭。管理员进入对应项目的 PlayMix 页面启用凭据，保存只显示一次的访问令牌和签名密钥。令牌仅用于拉取该项目发布内容。签名密钥单独交给回调接收端，使用与供应商凭据相同的服务端密钥加密存储。禁止将两项凭据放入前端、游戏包或仓库。

在受信任的构建机设置环境变量 `PLAYMIX_TOKEN`。在仓库根目录运行以下命令，将项目 ID、工作台地址和输出目录替换为实际值。远程使用 HTTPS，省略 `--interval` 可执行单次同步。

```bash
"$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" studio/sync_playmix.py \
  --url http://127.0.0.1:8765 --project default --output ./assets --interval 30
```

- 读取 `GET /api/playmix/{project}/manifest`，携带 `Authorization: Bearer <项目令牌>`。协议版本为 `studio.playmix.v1`。每个素材家族仅发布版本号最高的已确认版本。未审核的新版不会覆盖已发布的旧版。
- 通过同一凭据读取 `GET /api/playmix/{project}/files/{id}.png`。客户端校验 SHA-256，按差异下载并原子替换 `GameArtStudio/{project}/index.json`。游戏侧应以清单的 `assets` 为准，按 `family` 关联资源，按 `file` 定位 PNG，依据 `cols`、`rows`、`count`、`fps` 播放行优先的帧。历史文件保留。撤销凭据会阻止后续拉取，已下载的副本仍在本地。
- 已确认的八方向角色还提供 `directions` 文件校验表。同步客户端通过 `GET /api/playmix/{project}/directions/{id}/{name}` 拉取站立和行走图集、对应的两张法线图及 `set.json`。读取本地清单中的 `set` 路径，按动作的 `rows` 选择方向，按 `ticks` 播放各帧，每秒 60 tick。这里只同步图集和配置，不发布 HTML 和源工程。
- 按需为 API 和 Worker 设置 `STUDIO_PLAYMIX_CALLBACK` 并重启。接收地址由部署人员统一设置，支持 HTTPS 和本机回环 HTTP。启用凭据后新发生的事件才进入记录。未配置地址时只记录，过去记录不会补发。回调包含 `eventId`、`project`、`event`、`time` 以及相关任务或素材 ID。任务事件为 `job.done`、`job.failed`，审核事件为 `asset.submitted`、`asset.revise`、`asset.accepted`、`asset.pending`。
- 校验请求头 `X-Studio-Time` 的毫秒时间戳和 `X-Studio-Signature`。后者为 HMAC-SHA256 十六进制摘要，输入为时间戳、英文句点和原始请求体拼接的字节。可复用 `studio/sync_playmix.py` 中的 `verify_callback`，允许五分钟时差。按项目选取密钥，验签后按 `eventId` 去重，成功返回 2xx。失败最多尝试 5 次。事件可重复或乱序，收到变更后重新读取清单。
- 测试覆盖本机回调验签、增量拉取、切版、撤销和项目权限。实际游戏的清单加载逻辑由目标工程接入。
