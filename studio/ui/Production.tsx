import { ProviderKeys } from './ProviderKeys'
import { useEffect, useState } from 'react'
import { RefreshCw, Save, Download, RotateCcw, Check, ShieldCheck, LockKeyhole } from 'lucide-react'
import { api, type Context, type Job, request, download } from './core'

export const omniModel = 'gemini/gemini-omni-1.2-flash'
export const effects = ['sequence', 'fx', 'ai']
export const effectNames = ['AI 动态序列', '程序化粒子', 'AI 单张特效']
export const actions = ['待机', '行走', '奔跑', '跳跃', '施法', '受击']
type Model = {
  id: string
  kind: string
  provider: string
  label: string
  enabled: boolean
  reason: string
  notice?: string
  editOnly?: boolean
}
type Provider = {
  id: string
  name: string
  configured: boolean
  enabled: boolean
  remaining: number
  editors: boolean
  directUpload: boolean
  kinds: string[]
}
type Defaults = { imageModel: string; videoModel: string; effects: string; fps: number }
export type Catalog = {
  codex: boolean
  clip: boolean
  models: Model[]
  providers: Provider[]
  defaults: Defaults
}

export function Models({ ctx }: { ctx: Context }) {
  const [state, setState] = useState<Catalog>()
  const [config, edit] = useState<Defaults>()
  const [loading, setLoading] = useState(false)
  const [kind, tab] = useState('image')
  async function check() {
    setLoading(true)
    try {
      const result = await request<Catalog>('models')
      setState(result)
      edit(
        Object.assign(
          { imageModel: 'codex-image_gen', videoModel: 'sprite', effects: 'sequence', fps: 10 },
          result.defaults,
        ),
      )
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    void check()
  }, [])
  async function save() {
    setLoading(true)
    try {
      edit(await request<Defaults>('preferences', config))
      ctx.notify('已保存，新的生成任务将使用这些设置')
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      setLoading(false)
    }
  }
  const options = (type: string) =>
    state?.models
      .filter((m) => m.kind === type && m.id !== omniModel)
      .map((m) => (
        <option key={m.id} value={m.id} disabled={!m.enabled && m.id !== 'codex-image_gen'}>
          {m.label}
          {m.notice && ' · ' + m.notice}
          {!m.enabled ? ' · ' + m.reason : ''}
        </option>
      ))
  return (
    <>
      <div className="page-head">
        <h1>模型管理</h1>
        {ctx.draft?.from && (
          <button className="btn" onClick={() => history.back()}>
            返回创作
          </button>
        )}
        <button className="btn" disabled={loading} onClick={check}>
          <RefreshCw className={loading ? 'spin' : ''} />
          重新检测
        </button>
      </div>
      {state && config && (
        <div className="split">
          <div className="panel stack">
            <h2>默认生成设置</h2>
            <label>
              图片模型
              <select
                value={config.imageModel}
                onChange={(e) => edit({ ...config, imageModel: e.target.value })}
              >
                {options('image')}
              </select>
            </label>
            <small className={state.codex ? 'done' : 'failed'}>
              {state.codex
                ? 'Codex 已通过 ChatGPT 登录，生图使用订阅额度。'
                : '请先在本机使用 codex login 登录 ChatGPT。'}
            </small>
            <label>
              视频模型
              <select
                value={config.videoModel}
                onChange={(e) => edit({ ...config, videoModel: e.target.value })}
              >
                <option value="sprite">不调用视频模型 · 使用图片序列</option>
                {options('video')}
              </select>
            </label>
            <small>
              {state.models.some((m) => m.kind === 'video' && m.enabled)
                ? '已解锁付费图生视频。'
                : '配置 xAI、BytePlus 或 fal.ai 密钥后可选择默认视频模型。'}
              Gemini Omni 仅在创作页按次选择。
              {state.clip ? '本机 FFmpeg 可处理已有视频。' : '未检测到 FFmpeg，动画打包需要此工具。'}
            </small>
            <label>
              默认特效方式
              <select value={config.effects} onChange={(e) => edit({ ...config, effects: e.target.value })}>
                {effects.map((v, i) => (
                  <option key={v} value={v}>
                    {effectNames[i]}
                  </option>
                ))}
              </select>
            </label>
            <Fps value={config.fps} set={(fps) => edit({ ...config, fps })} />
            <button className="btn primary" disabled={loading || ctx.role !== 'admin'} onClick={save}>
              <Save />
              保存设置
            </button>
            {ctx.role === 'admin' && <ProviderKeys ctx={ctx} catalog={state} refresh={check} />}
          </div>
          <div className="panel stack">
            <h2>
              <ShieldCheck />
              模型目录
            </h2>
            <p>默认使用 Codex 生图。以下型号来自 Forge 能力目录，配置密钥后可用性仍取决于服务商账户权限。</p>
            <div className="chips">
              {['image', 'video'].map((key, i) => (
                <button key={key} className={kind === key ? 'selected' : ''} onClick={() => tab(key)}>
                  {i ? '视频' : '图片'}模型
                </button>
              ))}
            </div>
            <div className="model-list">
              {state.models
                .filter((m) => m.kind === kind)
                .map((m) => (
                  <div key={m.id} className="row">
                    <div className="grow">
                      <strong>
                        {m.label}
                        {m.notice && ' · ' + m.notice}
                      </strong>
                      <small>
                        {m.provider} · {m.reason}
                      </small>
                    </div>
                    {m.enabled ? <Check className="done" /> : <LockKeyhole />}
                  </div>
                ))}
            </div>
          </div>
        </div>
      )}
    </>
  )
}
export function Fps({ value, set }: { value: number; set: (v: number) => void }) {
  return (
    <label>
      动画帧率 · {value} FPS
      <input type="range" min="4" max="24" value={value} onChange={(e) => set(+e.target.value)} />
    </label>
  )
}
const terrain: Record<string, string> = { g: '地面', p: '道路', w: '水域', b: '障碍', s: '起点', e: '终点' }
export function defaultGrid(size: string) {
  const [w, h] = size.split('x').map((s) => +s / 64)
  return Array.from({ length: w * h }, (_, i) => {
    const x = i % w,
      y = Math.floor(i / w)
    if (y === h / 2 && x === 1) return 's'
    if (y === h / 2 && x === w - 2) return 'e'
    if (Math.abs(y - h / 2) < 2) return 'p'
    if ((x - w * 0.7) ** 2 + (y - h * 0.23) ** 2 < 6) return 'w'
    if (x >= 3 && x <= 5 && y > h - 5) return 'b'
    return 'g'
  }).join('')
}
export function Board({
  size,
  cells,
  onChange,
  background,
}: {
  size: string
  cells: string
  onChange: (v: string) => void
  background: string
}) {
  const [paint, setPaint] = useState('b')
  const [w, h] = size.split('x').map((s) => +s / 64)
  function draw(i: number) {
    if (cells[i] === paint || 'se'.includes(cells[i])) return
    const next = Array.from(cells)
    if ('se'.includes(paint)) next[cells.indexOf(paint)] = 'p'
    next[i] = paint
    onChange(next.join(''))
  }
  return (
    <div className="panel stack">
      <div className="row between">
        <h3>
          地形与碰撞 · {w} × {h}
        </h3>
        <button className="link" onClick={() => onChange(defaultGrid(size))}>
          <RotateCcw />
          重置
        </button>
      </div>
      <div className="chips paint">
        {Object.entries(terrain).map(([c, label]) => (
          <button key={c} onClick={() => setPaint(c)} className={paint === c ? 'selected' : ''}>
            <i className={'tile ' + c} />
            {label}
          </button>
        ))}
      </div>
      <div
        className={'board ' + (background ? 'overlay' : '')}
        style={{
          aspectRatio: w + '/' + h,
          maxWidth: (540 * w) / h,
          gridTemplateRows: 'repeat(' + h + ',minmax(0,1fr))',
          gridTemplateColumns: 'repeat(' + w + ',1fr)',
          backgroundImage: background ? 'url(' + background + ')' : undefined,
        }}
      >
        {Array.from(cells).map((c, i) => (
          <button
            key={i}
            className={'tile ' + c}
            title={terrain[c] + ' ' + ((i % w) + 1) + ',' + (Math.floor(i / w) + 1)}
            onPointerDown={(e) => {
              e.preventDefault()
              draw(i)
            }}
            onPointerEnter={(e) => {
              if (e.buttons === 1 && !'se'.includes(paint)) draw(i)
            }}
            onClick={(e) => {
              if (e.detail === 0) draw(i)
            }}
          >
            {c === 's' ? '起' : c === 'e' ? '终' : ''}
          </button>
        ))}
      </div>
      <small>
        选中笔刷后点击或拖动绘制。水域和障碍会阻挡移动，起点与终点之间需保留通路。每格 64
        像素，导出前自动校验导航。
      </small>
    </div>
  )
}
export function Bundle({ job, ctx }: { job: Job; ctx: Context }) {
  const [unpacking, lock] = useState(false)
  async function unpack() {
    lock(true)
    try {
      const result = await request<{ ids: string[] }>('jobs/' + job.id + '/unpack', {})
      await ctx.refresh()
      ctx.notify('已在素材库保存 ' + result.ids.length + ' 件独立素材')
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const set = ctx.jobs.filter((j) => j.batch === job.batch)
  const group = !!job.batch && set.every((j) => j.status === 'done' && j.packaged)
  return (
    <div className="row wrap">
      {job.packaged ? (
        <button className="btn" onClick={() => download(api('bundle/' + job.id), job.name + '.zip')}>
          <Download />
          资源包
        </button>
      ) : null}
      {job.packaged && ['props', 'styles', 'side'].includes(job.tool) && ctx.role !== 'viewer' && (
        <button className="btn" disabled={unpacking} onClick={unpack}>
          分件入库
        </button>
      )}
      {group && (
        <button
          className="btn"
          onClick={() =>
            download(api('collection/' + job.batch), '整套素材-' + job.batch.slice(0, 6) + '.zip')
          }
        >
          <Download />
          下载整套
        </button>
      )}
      {job.packaged && (job.cells || ['turn', 'directions', 'world'].includes(job.tool)) ? (
        <button className="btn" onClick={() => window.open(api('preview/' + job.id), '_blank', 'noopener')}>
          {job.tool === 'turn' ? '旋转与破碎' : job.tool === 'directions' ? '试玩角色' : '试玩地图'}
        </button>
      ) : null}
    </div>
  )
}
