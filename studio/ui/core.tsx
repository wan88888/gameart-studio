import type { Draft, ProductionData, Options } from './catalog'
import { useEffect, useRef, type ReactNode } from 'react'
import {
  Palette,
  ClipboardCheck,
  Workflow,
  FileSpreadsheet,
  Combine,
  Cable,
  LayoutDashboard,
  FolderOpen,
  ListChecks,
  UserRound,
  Clapperboard,
  Box,
  Mountain,
  Sparkles,
  PanelsTopLeft,
  Grid3X3,
  ImageUpscale,
  CirclePlay,
  Layers,
  Cpu,
  X,
  Star,
  ArrowUpRight,
  ChevronRight,
  WandSparkles,
  UploadCloud,
  Download,
  Heart,
} from 'lucide-react'

export const modules = [
  {
    id: 'character',
    label: '角色生成',
    icon: UserRound,
    color: '#fff0e2',
    example: '一位白发精灵游侠，身穿墨绿色斗篷，佩戴金色树叶胸针',
    views: ['正面全身', '侧面全身', '四分之三视角', '背面全身'],
  },
  {
    id: 'animation',
    label: '动画生成',
    icon: Clapperboard,
    color: '#e9f2ff',
    example: '保持服饰和体型一致，动作轻盈，发梢随动作摆动',
    views: ['跟随参考图', '侧面', '正面', '背面'],
  },
  {
    id: 'item',
    label: '道具生成',
    icon: Box,
    color: '#fff4d9',
    example: '装满金币的红色宝箱，镶嵌绿宝石，金属包边',
    views: ['道具图标', '金币', '宝箱', '消除元素', '药水'],
  },
  {
    id: 'scene',
    label: '场景生成',
    icon: Mountain,
    color: '#e3f6ed',
    example: '清晨的风车山谷，河流穿过村庄，远处有雪山和城堡',
    views: ['横版背景', '俯视地图', '等距场景', '无缝地形'],
  },
  {
    id: 'effect',
    label: '特效生成',
    icon: Sparkles,
    color: '#f2ebff',
    example: '环形紫色魔法能量爆发，中心闪烁白光，周围点缀星屑',
    views: ['爆炸特效', '消除特效', '奖励特效', '魔法特效'],
  },
  {
    id: 'ui',
    label: 'UI 生成',
    icon: PanelsTopLeft,
    color: '#e4f6fc',
    example: '蓝金色星星按钮，圆润倒角，金色包边和白色小翅膀',
    views: ['按钮', '弹窗', '图标', '进度条', '面板'],
  },
]
export const tools = [
  {
    id: 'sheet',
    label: 'Sprite Sheet',
    icon: Grid3X3,
    color: '#e8f1ff',
    ink: '#437fed',
    desc: '自动切图、合图与图集打包',
  },
  {
    id: 'process',
    label: '图片后处理',
    icon: ImageUpscale,
    color: '#e1f7ef',
    ink: '#18a47d',
    desc: '自动抠图、缩放与去白边',
  },
  {
    id: 'preview',
    label: '动画预览',
    icon: CirclePlay,
    color: '#f1eaff',
    ink: '#8c5ae8',
    desc: '在线播放、调速与逐帧查看',
  },
]
export const basic = [
  { id: 'home', label: '工作台', icon: LayoutDashboard },
  { id: 'library', label: '素材库', icon: FolderOpen },
  { id: 'queue', label: '任务队列', icon: ListChecks },
]
export const batch = { id: 'batch', label: '批量生成', icon: Layers }
export const models = { id: 'models', label: '模型管理', icon: Cpu }
export const productionPages = [
  { id: 'atelier', label: '精灵工坊', icon: WandSparkles },
  { id: 'templates', label: '模板与档案', icon: Palette },
  { id: 'flows', label: '工作流编辑器', icon: Workflow },
  { id: 'spreadsheet', label: '表格生成', icon: FileSpreadsheet },
  { id: 'review', label: '协作审核', icon: ClipboardCheck },
  { id: 'stage', label: '组合预览', icon: Combine },
  { id: 'playmix', label: 'PlayMix', icon: Cable },
]
export const pages = [...basic, ...modules, ...tools, batch, models, ...productionPages]
export const kinds: Record<string, string> = {
  character: '角色',
  animation: '动画',
  item: '道具',
  scene: '场景',
  effect: '特效',
  ui: 'UI',
  sheet: '图集',
  image: '图片',
}
export type Grid = { cols: number; rows: number; count: number; fps: number }
export type Asset = Grid & {
  id: string
  name: string
  kind: string
  source: string
  prompt: string
  family: string
  version: number
  width: number
  height: number
  star: number
  created: number
}
export type Job = {
  tool: string
  model: string | null
  paid: boolean
  qc: '' | 'clear' | 'warn' | 'fail'
  brief: string
  templates: Options
  size: string
  style: string
  verdict: 'submitted' | 'pending' | 'accepted' | 'revise' | null
  cancel_requested: number
  packaged: number
  stage: string
  mode: string
  view: string
  action: string
  cells: string
  batch: string
  parent: string
  id: string
  name: string
  kind: string
  status: string
  asset: string
  error: string
  created: number
}
export type Context = ProductionData & {
  draft?: Draft
  username: string
  launch: (page: string, draft: Draft) => void
  role: 'admin' | 'editor' | 'viewer'
  assets: Asset[]
  jobs: Job[]
  go: (id: string, input?: Asset) => void
  inspect: (item: Asset) => void
  star: (item: Asset) => void
  refresh: () => Promise<void>
  notify: (msg: string) => void
  input?: Asset
}
export const activeProject = sessionStorage.getItem('studio-project') || 'default'
export function api(path: string) {
  return '/api/' + path + (activeProject === 'default' ? '' : '?project=' + encodeURIComponent(activeProject))
}
export const file = (a: Asset, thumb = false) => api('file/' + a.id + (thumb ? '.webp' : '.png'))
export const latest = (all: Asset[]) => {
  const seen = new Set<string>()
  return all.filter((a) => !seen.has(a.family) && seen.add(a.family))
}
export const clock = (stamp: number) =>
  new Date(stamp).toLocaleString('zh-CN', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
export async function request<T>(path: string, data?: unknown): Promise<T> {
  const response = await fetch(
    api(path),
    data
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }
      : {},
  )
  if (response.status === 401 && path !== 'login') window.dispatchEvent(new Event('studio-expired'))
  if (response.status === 404 && path === 'state' && activeProject !== 'default') {
    sessionStorage.removeItem('studio-project')
    location.reload()
  }
  if (!response.ok) throw Error((await response.json()).error || '请求失败，请重试')
  return response.json()
}
export function dataURL(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    if (blob.size > 35 * 1024 * 1024) return reject(Error('文件不能超过 35 MB'))
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(Error('无法读取文件'))
    reader.readAsDataURL(blob)
  })
}
export async function source(a: Asset) {
  return dataURL(await (await fetch(file(a))).blob())
}
export function download(href: string, name: string) {
  const a = document.createElement('a')
  a.download = name
  a.href = href
  a.click()
}
export function Dialog({
  title,
  close,
  children,
  wide = false,
}: {
  title: string
  close: () => void
  children: ReactNode
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  return (
    <dialog
      ref={ref}
      className={wide ? 'wide' : ''}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="dialog-body">
        <div className="row between">
          <h2>{title}</h2>
          <button className="icon" onClick={close} aria-label="关闭">
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  )
}
export function Upload({
  label,
  pick,
  multiple = false,
  accept = 'image/png,image/jpeg,image/webp',
  preview,
  mini = false,
}: {
  label: string
  pick: (files: File[]) => void
  multiple?: boolean
  accept?: string
  preview?: string
  mini?: boolean
}) {
  const ref = useRef<HTMLInputElement>(null)
  function send(files: FileList | null) {
    if (files?.length) pick(Array.from(files).slice(0, multiple ? 128 : 1))
  }
  return (
    <>
      <input
        hidden
        type="file"
        ref={ref}
        accept={accept}
        multiple={multiple}
        onChange={(e) => {
          send(e.target.files)
          e.target.value = ''
        }}
      />
      <button
        type="button"
        className={mini ? 'btn' : 'upload'}
        onClick={() => ref.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          send(e.dataTransfer.files)
        }}
      >
        {preview ? <img src={preview} alt="已选图片" /> : <UploadCloud />}
        {label}
      </button>
    </>
  )
}
export function Gallery({ items, ctx, pick }: { items: Asset[]; ctx: Context; pick?: (a: Asset) => void }) {
  return items.length ? (
    <div className="gallery">
      {items.map((a) => (
        <article className="asset" key={a.id}>
          <button className="cover" onClick={() => (pick ? pick(a) : ctx.inspect(a))}>
            <div className="thumb checked">
              <img
                src={file(a, true)}
                alt={a.name}
                className={a.source === 'sample' && a.count === 1 ? 'fill' : ''}
              />
            </div>
            <div className="caption">
              <strong>{a.name}</strong>
              <small>{kinds[a.kind]}</small>
            </div>
          </button>
          {!pick && ctx.role !== 'viewer' && (
            <button
              aria-label={a.star ? '取消收藏' : '收藏'}
              className={'heart ' + (a.star ? 'liked' : '')}
              onClick={() => ctx.star(a)}
            >
              <Heart fill={a.star ? 'currentColor' : 'none'} />
            </button>
          )}
        </article>
      ))}
    </div>
  ) : (
    <div className="empty">
      <Star />
      没有找到素材
    </div>
  )
}
export function Picker({
  ctx,
  close,
  onPick,
}: {
  ctx: Context
  close: () => void
  onPick: (a: Asset) => void
}) {
  return (
    <Dialog wide title="从素材库选择" close={close}>
      <Gallery
        items={latest(ctx.assets)}
        ctx={ctx}
        pick={(a) => {
          onPick(a)
          close()
        }}
      />
    </Dialog>
  )
}
export function Creators({ go }: { go: Context['go'] }) {
  return (
    <div className="creators">
      {modules.map((m) => (
        <button key={m.id} className="creator" style={{ backgroundColor: m.color }} onClick={() => go(m.id)}>
          <img src={'/art/' + m.id + '.webp'} alt="" />
          <strong>{m.label}</strong>
          <ArrowUpRight />
        </button>
      ))}
    </div>
  )
}
export function Home({ ctx, create }: { ctx: Context; create: () => void }) {
  return (
    <>
      <div className="hero">
        <h1>AI 游戏美术工作台</h1>
        <p>从角色到场景，一站式创作你的游戏素材</p>
        <div className="row">
          <button className="btn primary" onClick={create}>
            <WandSparkles />
            开始创作
          </button>
          <button className="btn" onClick={() => ctx.go('batch')}>
            <Layers />
            批量生成
          </button>
        </div>
      </div>
      <section>
        <h2>
          <Sparkles />
          AI 创作
        </h2>
        <Creators go={ctx.go} />
      </section>
      <section>
        <h2>
          <Grid3X3 />
          常用工具
        </h2>
        <div className="tools">
          {tools.map((t) => (
            <button key={t.id} onClick={() => ctx.go(t.id)}>
              <i style={{ background: t.color, color: t.ink }}>
                <t.icon />
              </i>
              <span>
                <strong>{t.label}</strong>
                <small>{t.desc}</small>
              </span>
              <ChevronRight />
            </button>
          ))}
        </div>
      </section>
      <section>
        <h2>
          <Workflow />
          团队生产
        </h2>
        <div className="production-shortcuts">
          {productionPages.map((p) => (
            <button key={p.id} onClick={() => ctx.go(p.id)}>
              <p.icon />
              {p.label}
            </button>
          ))}
        </div>
      </section>
      <section>
        <div className="row between">
          <h2>
            <FolderOpen />
            最近素材
          </h2>
          <button className="link" onClick={() => ctx.go('library')}>
            查看全部 <ChevronRight />
          </button>
        </div>
        <Gallery ctx={ctx} items={latest(ctx.assets).slice(0, 5)} />
      </section>
    </>
  )
}
export function DownloadButton({ href, name }: { href: string; name: string }) {
  return (
    <button className="btn" onClick={() => download(href, name)}>
      <Download />
      下载 PNG
    </button>
  )
}
