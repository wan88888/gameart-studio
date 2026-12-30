import type { Draft } from './catalog'
import { Templates } from './Templates'
import { Spreadsheet } from './Spreadsheet'
import { Editor } from './Drafts'
import { Home, remember } from './Home'
import { useCompletion } from './Activity'
import { NextSteps } from './NextSteps'
import { Atelier } from './Atelier'
import { Stage } from './Stage'
import { ReviewDesk, AssetFeedback } from './ReviewDesk'
import { PlayMix } from './PlayMix'
import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  FolderOpen,
  Heart,
  ImagePlus,
  Layers,
  Menu,
  PanelLeft,
  Search,
  X,
} from 'lucide-react'
import {
  type Asset,
  type Context,
  Dialog,
  Upload,
  Creators,
  DownloadButton,
  pages,
  productionPages,
  basic,
  modules,
  tools,
  batch,
  models,
  kinds,
  file,
  clock,
  dataURL,
  download,
  request,
} from './core'
import { Bundle, Models } from './Production'
import { Generate, Queue } from './Generate'
import { MotionReport } from './Timing'
import { Tools } from './Tools'
import './style.css'
import './production.css'
import './creation.css'
import './productionPlus.css'
import { Library, AssetLinks, ExportPanel } from './Library'
import { Gate, WorkspaceDialog, type Workspace, type Actor } from './Workspace'
import { activeProject, api } from './core'

function Details({ ctx, a, close }: { ctx: Context; a: Asset; close: () => void }) {
  const versions = ctx.assets.filter((x) => x.family === a.family)
  const job = ctx.jobs.find((j) => j.asset === a.id)
  return (
    <Dialog wide title={a.name} close={close}>
      <div className="details">
        <div className="checked">
          {job?.tool === 'idle' && job.packaged ? (
            <img src={api('idle-preview/' + job.id)} alt="原角色与待机动画对比" />
          ) : (
            <img src={file(a)} alt={a.name} />
          )}
        </div>
        <div className="stack">
          <div className="row between">
            <h3>
              {kinds[a.kind]} · {a.width} × {a.height}
            </h3>
            <button
              disabled={ctx.role === 'viewer'}
              aria-label="收藏"
              className={'icon ' + (a.star ? 'liked' : '')}
              onClick={() => ctx.star(a)}
            >
              <Heart fill={a.star ? 'currentColor' : 'none'} />
            </button>
          </div>
          <small>
            {a.source === 'sample'
              ? '示例素材'
              : a.source === 'codex-cli'
                ? 'Codex · image_gen'
                : a.source.startsWith('part:')
                  ? '工坊 · 分件素材'
                  : a.source === 'forge'
                    ? 'Forge · 本地工坊'
                    : a.source === 'code'
                      ? '程序化绘制'
                      : a.source.startsWith('api:')
                        ? job?.model || a.source
                        : a.source === 'video'
                          ? '本地视频'
                          : '本地素材'}
            {a.count > 1 ? ' · ' + a.count + ' 帧' : ''}
          </small>
          {job?.mode === 'i2v' && (
            <>
              <video
                controls
                muted
                playsInline
                preload="metadata"
                className="generated-video"
                src={api('video/' + job.id)}
              />
              <DownloadButton name={a.name + '.mp4'} href={api('video/' + job.id)} />
            </>
          )}
          {job && <Bundle ctx={ctx} job={job} />}
          {a.count > 1 && <MotionReport key={a.id} asset={a} />}
          <AssetLinks ctx={ctx} a={a} />
          <NextSteps ctx={ctx} a={a} job={job} />
          <AssetFeedback key={a.id} ctx={ctx} asset={a} job={job} />
          {a.kind === 'scene' && (
            <button className="btn" onClick={() => ctx.go('scene', a)}>
              编辑地形与碰撞
            </button>
          )}
          {a.prompt && <p className="prompt">{a.prompt}</p>}
          <label>
            版本记录
            <select
              value={a.id}
              onChange={(e) => ctx.inspect(versions.find((i) => i.id === e.target.value)!)}
            >
              {versions.map((v) => (
                <option value={v.id} key={v.id}>
                  V{v.version} · {clock(v.created)}
                </option>
              ))}
            </select>
          </label>
          <div className="row wrap">
            <ExportPanel items={[a]} />
            {a.count > 1 && (
              <button
                className="btn"
                onClick={() => download(api('assets/' + a.id + '/gif'), a.name + '.gif')}
              >
                导出 GIF
              </button>
            )}
            <DownloadButton name={a.name + '-v' + a.version + '.png'} href={file(a)} />
            <button className="btn" onClick={() => ctx.go('process', a)}>
              图片后处理
            </button>
            <button className="btn" onClick={() => ctx.go('sheet', a)}>
              切分图集
            </button>
            <button className="btn" onClick={() => ctx.go('character', a)}>
              作为参考图
            </button>
          </div>
          {ctx.role !== 'viewer' && (
            <button
              className="link"
              onClick={async () => {
                if (!window.confirm('将「' + a.name + '」及全部版本移入回收站？可在工作区管理中恢复。'))
                  return
                try {
                  await request('trash', { family: a.family })
                  close()
                  await ctx.refresh()
                  ctx.notify('已移入回收站，可在工作区管理中恢复')
                } catch (e) {
                  ctx.notify((e as Error).message)
                }
              }}
            >
              移入回收站
            </button>
          )}
        </div>
      </div>
    </Dialog>
  )
}
function Import({ ctx, close }: { ctx: Context; close: () => void }) {
  const [name, setName] = useState(''),
    [kind, setKind] = useState('image'),
    [src, setSource] = useState('')
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  const save = async () => {
    setBusy(true)
    try {
      await request('save', { source: src, name, kind })
      await ctx.refresh()
      close()
      ctx.notify('素材已保存')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog title="导入素材" close={close}>
      <div className="stack">
        <Upload
          label={src ? '更换图片' : '上传 PNG、JPG 或 WebP'}
          preview={src}
          pick={async (files) => {
            try {
              setError('')
              setSource(await dataURL(files[0]))
              setName(files[0].name.replace(/\.[^.]+$/, ''))
            } catch (e) {
              setError((e as Error).message)
            }
          }}
        />
        <label>
          素材名称
          <input value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          类型
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {Object.entries(kinds).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {error && (
          <small role="alert" className="error">
            {error}
          </small>
        )}
        <button className="btn primary" onClick={save} disabled={!src || busy}>
          保存到素材库
        </button>
      </div>
    </Dialog>
  )
}

const current = () => pages.find((p) => p.id === location.hash.slice(1).split('/')[0])?.id || 'home'
const routeDraft = () =>
  current() === 'atelier' && location.hash.split('/')[1] ? { mode: location.hash.split('/')[1] } : undefined
function App({ user }: { user: Actor }) {
  const [page, setPage] = useState(current)
  const [mini, collapse] = useState(false),
    [mobile, showMenu] = useState(false)
  const [query, search] = useState('')
  const [modal, open] = useState('')
  const [detail, setDetail] = useState('')
  const [input, setInput] = useState<Asset>()
  const [draft, setDraft] = useState<Draft | undefined>(routeDraft)
  const [visit, renew] = useState(0)
  const [loaded, ready] = useState(false)
  const [toast, message] = useState('')
  const [state, update] = useState<Workspace>({
    feedback: {},
    presets: [],
    members: [],
    assets: [],
    jobs: [],
    trash: [],
    projects: [],
    queue: 'local',
  })
  const [online, connect] = useState(false)
  const sequence = useRef(0)
  const searchRef = useRef<HTMLInputElement>(null)
  const timer = useRef<number>(0)
  function notify(msg: string) {
    message(msg)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => message(''), 4000)
  }
  useCompletion(state.jobs, notify)
  async function refresh() {
    try {
      const ticket = ++sequence.current
      const next = await request<Workspace>('state')
      if (ticket === sequence.current) {
        update(next)
        ready(true)
      }
    } catch {
      notify('无法连接本地服务，请确认工作台已启动')
    }
  }
  useEffect(() => {
    void refresh()
    const onNav = () => {
      setPage(current())
      setInput(undefined)
      setDraft(routeDraft())
      renew((v) => v + 1)
      open('')
      search('')
      showMenu(false)
      window.scrollTo(0, 0)
    }
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        searchRef.current?.focus()
      }
      if (e.key === 'Escape') showMenu(false)
    }
    window.addEventListener('popstate', onNav)
    window.addEventListener('keydown', onKey)
    window.addEventListener('focus', refresh)
    return () => {
      window.removeEventListener('popstate', onNav)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('focus', refresh)
    }
  }, [])
  useEffect(() => {
    document.querySelector('nav [aria-current="page"]')?.scrollIntoView({ block: 'nearest' })
  }, [page])
  useEffect(
    () => remember(user.id, page, page === 'atelier' ? draft?.mode || 'directions' : ''),
    [page, draft, user.id],
  )
  const assigned = state.assets.filter((a) => {
    const e = state.feedback[a.id]?.at(-1)
    return e?.assignee === user.name && e.verdict === 'submitted'
  }).length
  const active = state.jobs.filter((j) => ['queued', 'running'].includes(j.status)).length
  useEffect(() => {
    let live = true,
      retry = 0,
      ws: WebSocket
    function subscribe() {
      ws = new WebSocket(
        (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/events',
      )
      ws.onmessage = () => {
        if (live) {
          connect(true)
          void refresh()
        }
      }
      ws.onclose = (e) => {
        if (!live) return
        connect(false)
        if (e.code === 4401) window.dispatchEvent(new Event('studio-expired'))
        else retry = window.setTimeout(subscribe, 4000)
      }
    }
    subscribe()
    return () => {
      live = false
      window.clearTimeout(retry)
      ws.close()
    }
  }, [])
  useEffect(() => {
    if (online) return
    const id = setInterval(refresh, active ? 2500 : 20000)
    return () => clearInterval(id)
  }, [active, online])
  function go(id: string, a?: Asset, seed?: Draft) {
    const hash = '#' + id + (id === 'atelier' && seed?.mode ? '/' + seed.mode : '')
    if (location.hash !== hash) history.pushState(null, '', hash)
    renew((v) => v + 1)
    setPage(id)
    open('')
    setInput(a)
    setDraft(seed)
    showMenu(false)
    search('')
    window.scrollTo(0, 0)
  }
  const ctx: Context = {
    ...state,
    role: user.role,
    username: user.name,
    userId: user.id,
    draft,
    launch: (id, d) => go(id, undefined, d),
    go,
    notify,
    refresh,
    input,
    inspect: (a) => {
      setDetail(a.id)
      open('detail')
    },
    star: async (a) => {
      try {
        await request('star', { family: a.family })
        await refresh()
      } catch (e) {
        notify((e as Error).message)
      }
    },
  }
  const nav = (items: typeof pages) =>
    items.map((p) => (
      <button
        key={p.id}
        className={page === p.id ? 'active' : ''}
        aria-current={page === p.id ? 'page' : undefined}
        title={p.label}
        onDragOver={(e) => {
          if (
            e.dataTransfer.types.includes('application/gameart') &&
            [...modules, ...tools, batch].some((x) => x.id === p.id)
          )
            e.preventDefault()
        }}
        onDrop={(e) => {
          e.preventDefault()
          const a = state.assets.find((x) => x.id === e.dataTransfer.getData('application/gameart'))
          if (a && [...modules, ...tools, batch].some((x) => x.id === p.id)) go(p.id, a)
        }}
        onClick={() => go(p.id)}
      >
        <p.icon />
        <span>{p.label}</span>
        {p.id === 'queue' && active > 0 && <b>{active}</b>}
        {p.id === 'review' && assigned > 0 && <b>{assigned}</b>}
      </button>
    ))
  const close = () => open('')
  const selected = state.assets.find((a) => a.id === detail)
  const label = pages.find((p) => p.id === page)!.label
  return (
    <div className={'app ' + (mini ? 'mini ' : '') + (mobile ? 'mobile' : '')}>
      {mobile && <button className="scrim" aria-label="关闭侧栏" onClick={() => showMenu(false)} />}
      <aside>
        <button className="brand" onClick={() => go('home')} title="GameArt Studio">
          <img src="/fox.svg" alt="" /> <span>GameArt Studio</span>
        </button>
        <nav>
          {nav(basic)}
          <h4>AI 创作</h4>
          {nav(modules)}
          <h4>工具箱</h4>
          {nav([...tools, batch])}
          <h4>团队生产</h4>
          {nav(productionPages)}
        </nav>
        <footer>
          {nav([models])}
          <button onClick={() => open('help')}>
            <BookOpen />
            <span>使用指南</span>
          </button>
        </footer>
      </aside>
      <div className="workspace">
        <header>
          <div className="row breadcrumbs">
            <button className="icon desktop" aria-label="收起或展开侧栏" onClick={() => collapse(!mini)}>
              <PanelLeft />
            </button>
            <button className="icon hamburger" aria-label="菜单" onClick={() => showMenu(true)}>
              <Menu />
            </button>
            <em />
            <button onClick={() => go('home')} className={page === 'home' ? 'here' : ''}>
              工作台
            </button>
            {page !== 'home' && (
              <>
                <ChevronRight />
                <strong>{label}</strong>
              </>
            )}
          </div>
          <div className="row actions">
            <div className="search">
              <Search />
              <input
                aria-label="搜索素材"
                ref={searchRef}
                value={query}
                placeholder="搜索素材..."
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && page !== 'library') go('library')
                }}
                onChange={(e) => {
                  if (page !== 'library') go('library')
                  search(e.target.value)
                }}
              />
              {query ? (
                <button aria-label="清空搜索" onClick={() => search('')}>
                  <X />
                </button>
              ) : (
                <kbd>⌘ K</kbd>
              )}
            </div>
            <button className="icon help" aria-label="帮助" onClick={() => open('help')}>
              <CircleHelp />
            </button>
            <em />
            <button
              className="avatar"
              aria-label="工作区管理"
              title="工作区管理"
              onClick={() => open('profile')}
            >
              <img src="/art/sample-0.webp" alt="" />
              <span className="project-name">{state.projects.find((p) => p.id === activeProject)?.name}</span>
              <ChevronDown />
            </button>
          </div>
        </header>
        <main key={visit}>
          {page === 'home' ? (
            <Home ctx={ctx} create={() => open('create')} />
          ) : page === 'library' ? (
            <Library
              ctx={ctx}
              detail={modal === 'detail' ? detail : ''}
              query={query}
              importFile={() => open('import')}
            />
          ) : page === 'queue' ? (
            <Queue ctx={ctx} />
          ) : page === 'templates' || page === 'flows' ? (
            <Templates ctx={ctx} flow={page === 'flows'} />
          ) : page === 'spreadsheet' ? (
            <Spreadsheet ctx={ctx} />
          ) : page === 'atelier' ? (
            loaded ? (
              <Atelier ctx={ctx} />
            ) : (
              <small>正在读取项目…</small>
            )
          ) : page === 'stage' ? (
            <Stage ctx={ctx} />
          ) : page === 'review' ? (
            <ReviewDesk ctx={ctx} />
          ) : page === 'playmix' ? (
            <PlayMix ctx={ctx} />
          ) : page === 'models' ? (
            <Models ctx={ctx} />
          ) : loaded ? (
            <Editor ctx={ctx} page={page}>
              {(context, form) =>
                tools.some((t) => t.id === page) ? (
                  <Tools ctx={context} page={page} form={form} />
                ) : (
                  <Generate ctx={context} page={page} form={form} />
                )
              }
            </Editor>
          ) : (
            <small>正在读取项目…</small>
          )}
        </main>
      </div>
      {modal === 'create' && (
        <Dialog wide title="选择创作类型" close={close}>
          <Creators go={go} />
        </Dialog>
      )}
      {modal === 'import' && <Import ctx={ctx} close={close} />}
      {modal === 'detail' && selected && <Details ctx={ctx} a={selected} close={close} />}
      {modal === 'profile' && (
        <WorkspaceDialog state={state} user={user} close={close} refresh={refresh} online={online} />
      )}
      {modal === 'help' && (
        <Dialog title="使用指南" close={close}>
          <div className="stack help-content">
            <h3>
              <ImagePlus />
              创建素材
            </h3>
            <p>
              选择创作类型，输入描述或上传参考图。默认通过本机 ChatGPT 登录使用
              Codex。付费模型需在模型管理中配置并在每次提交时确认。可在任务队列查看进度，完成后自动保存。
            </p>
            <h3>
              <BookOpen />
              继续创作
            </h3>
            <p>
              简单模式保留常用选项，专业模式可以设置模型和输出参数。看到“已保存到本机”后，可以从工作台恢复草稿。草稿含上传文件，仅保留在当前浏览器，请在共用电脑上及时删除。
            </p>
            <h3>
              <Layers />
              制作动画
            </h3>
            <p>
              从素材库打开角色，点击“生成动画”并勾选动作。已有图集、GIF
              和视频可以直接导入动画预览，设置行列数和帧率。
            </p>
            <h3>
              <FolderOpen />
              管理与导出
            </h3>
            <p>
              点击素材查看原图、下载或进入图片后处理。保存新版本后，可在详情页切换历史版本。使用 Sprite Sheet
              导出 PNG 序列与 JSON。
            </p>
            <button className="btn primary" onClick={() => open('create')}>
              开始创作
            </button>
          </div>
        </Dialog>
      )}
      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}
    </div>
  )
}
createRoot(document.getElementById('root')!).render(<Gate>{(user) => <App user={user} />}</Gate>)
