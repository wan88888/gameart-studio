import { Rooms } from './Rooms'
import { IdleEditor, baseIdle } from './Idle'
import { TemplatePreview, LiveView } from './LiveView'
import { Editor, type Form as DraftForm } from './Drafts'
import { Preflight, useUpload, useDimensions, mapIssue, friendly } from './Preflight'
import { useEffect, useRef, useState } from 'react'
import {
  Box,
  Compass,
  Footprints,
  Wind,
  Flame,
  Grid3X3,
  Map,
  Palette,
  Pencil,
  Scissors,
  Sparkles,
  Film,
  Undo2,
} from 'lucide-react'
import { api, type Context, type Asset, file, request, Upload, Gallery, Dialog, clock } from './core'
import { Bundle, type Catalog } from './Production'
import './atelier.css'

const tools = [
  [
    'directions',
    '八方向角色',
    'animation',
    Compass,
    '生成站立与四帧行走图集，含法线、脚底锚点、步点事件和可操作的角色预览。',
  ],
  [
    'idle',
    '动态待机',
    'animation',
    Wind,
    '用单张透明或纯色底全身图制作呼吸、眨眼与部件摆动。可先在本地查看部件划分。',
  ],
  [
    'paint',
    '精绘动作',
    'animation',
    Film,
    '用同一张角色原画分两次绘制关键姿势与精修图，逐帧对齐后检查抖动和滑步。',
  ],
  [
    'refine',
    '补帧与修复',
    'animation',
    Sparkles,
    '复用精绘动作的原始关键帧。可只做本地质检，或指定一帧修复后再补帧。',
  ],
  [
    'walk',
    '四拍行走',
    'animation',
    Footprints,
    '上传横排两格等宽透明像素图。左边站立，右边抬脚，身体对齐且朝向正面或背面。',
  ],
  [
    'turn',
    '旋转道具',
    'item',
    Box,
    '按模板生成多角度序列、法线、分层切片与碎片，在预览中拖动旋转或触发破碎。',
  ],
  [
    'props',
    '道具套图',
    'item',
    Grid3X3,
    '按行列拆分纯色底道具，独立抠图、还原像素并重新打包。资源包内含单图、名称对照与裁切坐标。',
  ],
  [
    'styles',
    '场景风格探索',
    'scene',
    Palette,
    '同一场景绘制多种风格，交付对比图和每种风格的原图。场景与每条风格说明至少 24 字。',
  ],
  [
    'side',
    '横版场景贴图',
    'scene',
    Box,
    '上传正视的横版场景部件。按原比例放到 1536 × 1024 的底板上，生成深度图，可另附发光贴图。',
  ],
  [
    'world',
    '地图试玩',
    'scene',
    Map,
    '把八方向角色放进底图。图片居中裁切至 480 × 320，标记障碍和起终点后即可导出试玩页面与地图包。',
  ],
  [
    'matte',
    '抠图与像素化',
    'character',
    Scissors,
    '适合纯色背景或透明素材。清理边缘并裁切留白，可同时统一角色高度与色数。',
  ],
  [
    'effects',
    '特效图集处理',
    'effect',
    Flame,
    '上传等距透明特效图集，修正预乘透明度、匹配色板并检查边缘截断。图集最大 419 万像素，有空帧时仅保留图集和预览。',
  ],
  [
    'edit',
    '像素修补',
    'item',
    Pencil,
    '在不超过 512 × 512 的原图上点选或拖动修补。保留原图，输出修改记录和修补前后对比。',
  ],
] as const
type Tool = (typeof tools)[number][0]
type Dot = [number, number, string]
const lines = (text: string) =>
  text
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)
const poses =
  '右脚落地，左臂前摆\n重心移到右脚，身体略下沉\n左腿向前经过，身体抬高\n左脚落地，右臂前摆\n重心移到左脚，身体略下沉\n右腿经过，准备回到第一帧'
const manners =
  '明亮的海岛像素风，浅青色海水搭配柔和的奶油白建筑，阴影使用深蓝色块。\n复古手绘水彩风，赭石屋顶、灰绿色植物和略带毛边的墨线，画面疏朗。\n暮色中的奇幻小镇，深紫色阴影配暖橙色灯光，像素轮廓清晰，细节丰富。'

function Pixels({ url, dots, change }: { url: string; dots: Dot[]; change: (d: Dot[]) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [im, load] = useState<HTMLImageElement>(),
    [ink, color] = useState('#fa692d'),
    [erase, toggle] = useState(false)
  useEffect(() => {
    const img = new Image()
    img.onload = () => load(img)
    img.src = url
  }, [url])
  const tooLarge = im && Math.max(im.width, im.height) > 512
  useEffect(() => {
    const c = canvas.current?.getContext('2d')
    if (!c || !im || tooLarge) return
    c.clearRect(0, 0, im.width, im.height)
    c.drawImage(im, 0, 0)
    for (const [x, y, v] of dots) {
      if (v === 'erase') c.clearRect(x, y, 1, 1)
      else {
        c.fillStyle = v
        c.fillRect(x, y, 1, 1)
      }
    }
  }, [im, dots, tooLarge])
  if (tooLarge) return <small className="error">图片过大，请先使用抠图与像素化或图片后处理缩小尺寸。</small>
  function draw(e: React.PointerEvent<HTMLCanvasElement>) {
    const el = e.currentTarget,
      b = el.getBoundingClientRect()
    const x = Math.floor(((e.clientX - b.left) * el.width) / b.width),
      y = Math.floor(((e.clientY - b.top) * el.height) / b.height)
    if (x < 0 || y < 0 || x >= el.width || y >= el.height || dots.length >= 1024) return
    const last = dots.at(-1)
    if (e.type === 'pointermove' && last?.[0] === x && last[1] === y) return
    change([...dots, [x, y, erase ? 'erase' : ink]])
  }
  return (
    <div className="stack compact">
      <div className="row wrap">
        <input
          aria-label="画笔颜色"
          type="color"
          value={ink}
          onChange={(e) => {
            color(e.target.value)
            toggle(false)
          }}
        />
        <button className={'btn ' + (erase ? 'selected' : '')} onClick={() => toggle(!erase)}>
          橡皮擦
        </button>
        <button className="btn" disabled={!dots.length} onClick={() => change(dots.slice(0, -1))}>
          <Undo2 />
          撤销
        </button>
        <small>{dots.length} / 1024</small>
      </div>
      <div className="pixel-scroll checked">
        <canvas
          aria-label="像素画布"
          ref={canvas}
          width={im?.width || 1}
          height={im?.height || 1}
          style={{ width: Math.max(360, (im?.width || 1) * 6) }}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId)
            draw(e)
          }}
          onPointerMove={(e) => {
            if (e.buttons === 1) draw(e)
          }}
        />
      </div>
    </div>
  )
}

function HandArea({ url, box, update }: { url: string; box: number[]; update: (v: number[]) => void }) {
  const start = useRef<number[]>([])
  function position(e: React.PointerEvent<HTMLDivElement>) {
    const b = e.currentTarget.getBoundingClientRect()
    return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height].map((v) =>
      Math.min(1, Math.max(0, v)),
    )
  }
  return (
    <div
      className="hand-area checked"
      onPointerDown={(e) => {
        start.current = position(e)
        e.currentTarget.setPointerCapture(e.pointerId)
      }}
      onPointerMove={(e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId) || !start.current.length) return
        const [x, y] = start.current,
          [a, b] = position(e)
        update([Math.min(x, a), Math.min(y, b), Math.max(x, a), Math.max(y, b)])
      }}
    >
      <img src={url} draggable={false} alt="拖动框选一只手" />
      {box.length > 0 && (
        <span
          style={{
            left: box[0] * 100 + '%',
            top: box[1] * 100 + '%',
            width: (box[2] - box[0]) * 100 + '%',
            height: (box[3] - box[1]) * 100 + '%',
          }}
        />
      )}
    </div>
  )
}

function Terrain({ url, grid, change }: { url: string; grid: string; change: (value: string) => void }) {
  const [brush, set] = useState('x')
  const labels: Record<string, string> = { x: '障碍', w: '水域', '.': '可走', s: '起点', e: '终点' }
  return (
    <div className="stack compact">
      <div className="row wrap">
        {Object.entries(labels).map(([key, name]) => (
          <button key={key} className={'btn ' + (key === brush ? 'selected' : '')} onClick={() => set(key)}>
            {name}
          </button>
        ))}
      </div>
      <div className="trial-grid" style={{ backgroundImage: 'url(' + url + ')' }}>
        {Array.from(grid, (c, i) => (
          <button
            key={i}
            title={labels[c]}
            data-land={c}
            onClick={() => {
              const copy = [...grid]
              if ('se'.includes(c)) return
              if ('se'.includes(brush)) copy[copy.indexOf(brush)] = '.'
              copy[i] = brush
              change(copy.join(''))
            }}
          >
            {'se'.includes(c) ? labels[c].slice(0, 1) : ''}
          </button>
        ))}
      </div>
    </div>
  )
}

const related: Record<string, Tool[]> = {
  character: ['directions', 'idle'],
  animation: ['idle', 'paint', 'walk', 'refine'],
  item: ['turn', 'props'],
  scene: ['styles', 'side', 'world'],
  effect: ['effects'],
  process: ['matte', 'edit'],
}
export const workshopTitle = (id: string) => tools.find((t) => t[0] === id)?.[1]
export function WorkshopLinks({
  blocked,
  ctx,
  page,
  image,
  name,
  prompt,
  fps,
}: {
  ctx: Context
  page: string
  blocked?: boolean
  image: string
  name: string
  prompt?: string
  fps?: number
}) {
  if (!related[page]) return null
  return (
    <div className="workshop-links row wrap">
      <small>精灵工坊</small>
      {related[page].map((id) => {
        const [, title, , Icon, hint] = tools.find((t) => t[0] === id)!
        const carry = id !== 'refine' && (image || name || prompt)
        return (
          <button
            key={id}
            disabled={blocked && id !== 'refine'}
            className="link"
            title={hint}
            onClick={() =>
              ctx.launch('atelier', carry ? { mode: id, name, prompt, image, fps } : { mode: id })
            }
          >
            <Icon />
            {title}
          </button>
        )
      })}
    </div>
  )
}

export function Atelier({ ctx }: { ctx: Context }) {
  const tool = tools.find(([t]) => t === ctx.draft?.mode)?.[0] || 'directions'
  return (
    <>
      <div className="page-head">
        <h1>精灵工坊</h1>
        <button className="btn" onClick={() => ctx.go('queue')}>
          任务队列
        </button>
      </div>
      <div className="forge-tools">
        {tools.map(([id, title, , Icon]) => (
          <button
            key={id}
            aria-pressed={tool === id}
            className={'btn ' + (tool === id ? 'selected' : '')}
            onClick={() => {
              if (id !== tool) ctx.launch('atelier', { mode: id })
            }}
          >
            <Icon />
            {title}
          </button>
        ))}
      </div>
      <Editor key={tool} page="atelier" tool={tool} ctx={ctx}>
        {(context, form) => (
          <>
            {form.controls}
            <Order ctx={context} tool={tool} editor={form} />
          </>
        )}
      </Editor>
    </>
  )
}

function Order({ ctx, tool, editor }: { ctx: Context; tool: Tool; editor: DraftForm }) {
  const { field, pro } = editor
  const [, title, kind, , hint] = tools.find(([id]) => id === tool)!
  const draft = ctx.draft?.mode === tool ? ctx.draft : undefined
  const [name, setName] = field('name', draft?.name || ''),
    [prompt, write] = field(
      'prompt',
      draft?.prompt || (tool === 'paint' ? '侧面行走，手臂自然交替摆动，保持原角色服饰。' : ''),
    )
  const [url, setURL] = field('url', draft?.image?.startsWith('data:') ? draft.image : ''),
    [picker, pick] = useState(false),
    [busy, lock] = useState(false),
    [error, warn] = useState(''),
    [connected, connect] = useState(false)
  const [assetId, saveId] = field('assetId', draft?.image?.startsWith('data:') ? '' : draft?.image || '')
  const [color, tint] = field('color', '#3387bb'),
    [mirror, reflect] = field('mirror', true),
    [form, shape] = field('form', 'chest'),
    [angles, spin] = field('angles', 16)
  const [rows, setRows] = field('rows', tool === 'effects' ? draft?.rows || 2 : 2),
    [cols, setCols] = field('cols', tool === 'effects' ? draft?.cols || 3 : 3),
    [labels, list] = field('labels', ''),
    [fps, speed] = field('fps', Math.min(24, Math.max(4, draft?.fps || 10)))
  const [pixels, pixelate] = field('pixels', true),
    [height, resize] = field('height', 64),
    [colors, limit] = field('colors', 40),
    [key, bg] = field('key', 'auto')
  const [idle, setIdle] = field('idle', baseIdle)
  const [small, setSmall] = field('small', '')
  const [ramp, setRamp] = field('ramp', ''),
    [unpremultiply, correct] = field('unpremultiply', false)
  const [tween, between] = field('tween', false),
    [fix, mend] = field('fix', ''),
    [frame, select] = field('frame', 1),
    [loop, cycle] = field('loop', true),
    [keys, setKeys] = field('keys', poses)
  const [foreground, describe] = field('foreground', ''),
    [shines, emit] = field('shines', '')
  const [view, face] = field('view', 'above'),
    [styles, compare] = field('styles', manners),
    [dots, change] = field<Dot[]>('dots', [])
  const [grip, grasp] = field('grip', ''),
    [box, mark] = field<number[]>('box', []),
    [hands, retouch] = field('hands', false)
  const [split, setSplit] = field('split', 0)
  const [smooth, setSmooth] = field('smooth', false)
  const [waterSpeed, setWaterSpeed] = field('speed', 1)
  const [waves, setWaves] = field('waves', 1)
  const [flow, setFlow] = field('flow', 'east')
  const [terrain, draw] = field('terrain', '.'.repeat(37) + 's' + '.'.repeat(19) + 'e' + '.'.repeat(38))
  const [ai, paint] = field('ai', !!(draft?.image || draft?.prompt)),
    [prior, usePrior] = field('prior', draft?.reference || '')
  const choices = ctx.jobs.filter(
    (j) =>
      j.status === 'done' &&
      j.tool === (tool === 'world' ? 'directions' : 'paint') &&
      ctx.assets.some((a) => a.id === j.asset),
  )
  const previous = choices.find((j) => j.id === (prior || choices[0]?.id))
  const needsPrior = tool === 'world' || tool === 'refine'
  const optional = ['directions', 'turn', 'props'].includes(tool)
  const codex = optional
    ? ai
    : (tool === 'idle' && idle.mode !== 'local') ||
      tool === 'paint' ||
      tool === 'styles' ||
      tool === 'side' ||
      (tool === 'refine' && (tween || !!fix.trim()))
  const requests =
    tool === 'idle'
      ? idle.mode === 'act'
        ? 4
        : 2
      : tool === 'side'
        ? shines.trim()
          ? 2
          : 1
        : tool === 'directions'
          ? mirror
            ? 4
            : 5
          : tool === 'styles'
            ? lines(styles).length
            : tool === 'paint'
              ? hands
                ? 3
                : 2
              : tool === 'refine'
                ? Number(tween) + Number(!!fix.trim())
                : 1
  const required =
    ['idle', 'paint', 'walk', 'world', 'edit', 'matte', 'side', 'effects'].includes(tool) ||
    (tool === 'props' && !codex)
  const canUpload = required || (codex && tool !== 'refine')
  const playback = tool === 'effects' || kind === 'animation' || tool === 'turn'
  const recent = ctx.jobs.filter((j) => j.tool === tool).slice(0, 4)
  useEffect(() => {
    request<Catalog>('models')
      .then((c) => connect(c.models.some((m) => m.id === 'codex-image_gen' && m.enabled)))
      .catch((e) => warn(e.message))
  }, [])
  const picture = useUpload()
  useEffect(() => {
    if (!draft?.image || draft.image.startsWith('data:') || editor.has('url')) return
    void upload(ctx.assets.find((x) => x.id === draft.image))
  }, [])
  function upload(file?: File | Asset) {
    return picture.read(file, (data) => {
      setURL(data)
      if (tool === 'idle') setIdle({ ...idle, regions: [] })
      saveId(file instanceof File ? '' : file?.id || '')
      change([])
      mark([])
      retouch(false)
      warn('')
      pick(false)
    })
  }
  const dims = useDimensions(canUpload ? url : '')
  function check(): string {
    if (ctx.role === 'viewer') return '当前账号仅可查看，请联系管理员开通编辑权限。'
    if (needsPrior && !previous)
      return '请先制作' + (tool === 'world' ? '八方向角色' : '精绘动作') + '，或重新选择有效的源任务。'
    if (canUpload && picture.issue) return picture.issue
    if (required && !url) return tool === 'world' ? '请上传地图底图。' : '请上传源图片，或从素材库选择。'
    if (dims.error) return dims.error
    const { width: w, height: h } = dims
    if (tool === 'edit' && Math.max(w, h) > 512)
      return '图片为 ' + w + ' × ' + h + '，请在图片后处理中缩小至 512 × 512 以内。'
    if (tool === 'edit' && !dots.length) return '请在画布上点选需要修补的像素。'
    if (tool === 'walk' && (w % 2 || Math.max(w, h) > 1024))
      return '请上传两格等宽图片，宽度必须为偶数且最长边不超过 1024 像素。'
    if (tool === 'matte' && Math.max(w, h) > 4096) return '请先将原图缩小至最长边 4096 像素以内。'
    if (tool === 'idle') {
      if (idle.mode === 'act' && !idle.act.trim()) return '请填写特殊动作。'
      if (!idle.head && idle.regions.some((p) => p.role === 'eye')) return '眨眼需要开启面部锁定。'
      if (idle.mode === 'rigid' && idle.regions.some((p) => ['hair', 'cape', 'tail'].includes(p.role)))
        return '刚性模式请移除摆动区域，改用独立部件。'
    }
    if (tool === 'world') return mapIssue(terrain, 12)
    if (
      ['effects', 'props'].includes(tool) &&
      [rows, cols].some((n) => !Number.isInteger(n) || n < 1 || n > 6)
    )
      return '行数和列数均需填写 1 至 6 的整数。'
    if (tool === 'effects') {
      if (w * h > 4194304 || w % cols || h % rows || rows * cols < 2)
        return '当前图片 ' + w + ' × ' + h + '，请设置能整除宽高的网格，至少两帧，最大 4194304 像素。'
      if (ramp.trim() && !/^#?[a-f0-9]{6}(\s*,\s*#?[a-f0-9]{6}){1,15}$/i.test(ramp.trim()))
        return '请填写 2 至 16 个六位色值，用英文逗号分隔。'
    }
    if (tool === 'props' && lines(labels).length && lines(labels).length !== rows * cols)
      return (
        '网格共 ' + rows * cols + ' 格，已填 ' + lines(labels).length + ' 个名称，请每格填写一个或全部留空。'
      )
    if (
      ['paint', 'matte', 'idle'].includes(tool) &&
      pixels &&
      (!Number.isInteger(height) || height < 24 || height > 192)
    )
      return '角色高度应为 24 至 192 的整数，请在专业模式调整。'
    if (tool === 'paint') {
      if (!prompt.trim() || lines(keys).length !== 6)
        return '请填写动作描述和 6 个关键姿势，当前 ' + lines(keys).length + ' 个。'
      if (hands && (!grip.trim() || !box.length)) return '请框选手部并描述手部姿势。'
    }
    if (tool === 'side' && !foreground.trim()) return '请填写突出墙面的部件，例如店铺招牌。'
    if (tool === 'styles') {
      const list = lines(styles)
      if ([...prompt.trim()].length < 24) return '场景描述还差 ' + (24 - [...prompt.trim()].length) + ' 字。'
      if (list.length < 3 || list.length > 6 || new Set(list).size !== list.length)
        return '请提供 3 至 6 种不同的风格，每行一种。'
      const i = list.findIndex((s) => [...s].length < 24)
      if (i >= 0) return '第 ' + (i + 1) + ' 条风格说明还差 ' + (24 - [...list[i]].length) + ' 字。'
    }
    const long = lines(
      tool === 'styles' ? styles : tool === 'props' ? labels : tool === 'paint' ? keys : '',
    ).findIndex((s) => [...s].length > 180)
    if (long >= 0) return '第 ' + (long + 1) + ' 条内容超过 180 字，请缩短。'
    if (codex && !connected) return '请在服务端使用 ChatGPT 登录 Codex 后重新检测。'
    return ''
  }
  const issue = check()
  async function submit() {
    if (busy || issue) return
    lock(true)
    warn('')
    try {
      const settings = {
        idle: { idle, small, key, height, colors },
        directions: { color, mirror },
        turn: { color, form, angles },
        props: { rows, cols, labels: lines(labels), colors },
        effects: { rows, cols, ramp, unpremultiply },
        matte: { pixels, key, height, colors },
        paint: {
          small,
          poses: lines(keys),
          loop,
          key,
          height,
          colors,
          hand: hands ? box : undefined,
          grip: hands ? grip : undefined,
        },
        refine: { tween, fix, frame },
        styles: { view, styles: lines(styles) },
        world: { terrain, split, smooth, speed: waterSpeed, waves, flow },
        side: { foreground, shines, key },
        walk: {},
        edit: { dots },
      }
      const recipe = { tool, codex, ...settings[tool], source: needsPrior ? previous?.id : '' }
      const { ids } = await request<{ ids: string[] }>('generate', {
        requestId: editor.requestId,
        items: [
          {
            mode: 'atelier',
            recipe,
            kind,
            size: '1536x1024',
            name: name.trim() || title,
            view: title,
            prompt: prompt.trim(),
            fps,
            revisionOf: draft?.revisionOf,
            replay: draft?.replay,
          },
        ],
        reference: canUpload ? url : '',
        referenceId: canUpload && url ? assetId : undefined,
      })
      await editor.finish(ids, { prior: previous?.id || '' })
      await ctx.refresh()
      ctx.notify(title + '已加入任务队列')
    } catch (e) {
      warn(friendly(e))
    } finally {
      lock(false)
    }
  }
  return (
    <div className="split forge-order">
      <div className="panel stack" onChange={() => warn('')}>
        <div>
          <h2>
            {title}
            {draft?.revisionOf ? ' · 新版本' : ''}
          </h2>
          <p>{hint}</p>
          {draft?.feedback && <p className="review-event">审核意见 · {draft.feedback}</p>}
        </div>
        <label>
          素材名称
          <input placeholder={title} maxLength={48} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        {optional && (
          <div className="row wrap">
            <button className={'btn ' + (!ai ? 'selected' : '')} onClick={() => paint(false)}>
              {tool === 'props' ? '拆分已有套图' : '本地模板'}
            </button>
            <button className={'btn ' + (ai ? 'selected' : '')} onClick={() => paint(true)}>
              Codex 绘制
            </button>
          </div>
        )}
        {needsPrior && (
          <label>
            {tool === 'world' ? '八方向角色' : '精绘动作'}
            <select
              disabled={!choices.length}
              value={previous?.id || ''}
              onChange={(e) => usePrior(e.target.value)}
            >
              {!choices.length && (
                <option>本项目尚无成品，请先生成{tool === 'world' ? '八方向角色' : '精绘动作'}</option>
              )}
              {choices.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.name} · {clock(j.created)}
                </option>
              ))}
            </select>
          </label>
        )}
        {canUpload && (
          <div className="stack compact">
            <div className="row between">
              <strong>{tool === 'world' ? '地图底图' : required ? '源图片' : '参考图（可选）'}</strong>
              <button className="link" onClick={() => pick(true)}>
                从素材库选择
              </button>
            </div>
            <Upload
              label={url ? '更换图片' : '点击上传或拖放图片'}
              pick={(files) => upload(files[0])}
              preview={url}
            />
            {(url || picture.issue) && (
              <button
                className="link"
                onClick={() => {
                  picture.cancel()
                  setURL('')
                  change([])
                  retouch(false)
                  mark([])
                }}
              >
                清除图片
              </button>
            )}
          </div>
        )}
        {tool === 'idle' && (
          <>
            {ctx.presets.some((p) => p.kind === 'profile') && (
              <label>
                角色档案
                <select
                  value={assetId}
                  onChange={(e) => void upload(ctx.assets.find((a) => a.id === e.target.value))}
                >
                  <option value="">选用档案原画</option>
                  {ctx.presets
                    .filter((p) => p.kind === 'profile' && ctx.assets.some((a) => a.id === p.reference))
                    .map((p) => (
                      <option key={p.id} value={p.reference}>
                        {p.name}
                      </option>
                    ))}
                </select>
              </label>
            )}
            <IdleEditor
              user={ctx.userId}
              key={assetId}
              url={url}
              settings={idle}
              change={setIdle}
              recipe={{ tool, idle, key, height, colors, codex }}
            />
            {codex && (
              <label>
                呼吸幅度
                <input
                  value={small}
                  maxLength={160}
                  placeholder="默认头部下沉四分之一个头高"
                  onChange={(e) => setSmall(e.target.value)}
                />
              </label>
            )}
          </>
        )}
        {tool === 'edit' && url && <Pixels key={url} url={url} dots={dots} change={change} />}
        {tool === 'world' && url && (
          <>
            <Terrain url={url} grid={terrain} change={draw} />
            {terrain.includes('w') && (
              <>
                <h3>水面环境</h3>
                <label className="row">
                  <input type="checkbox" checked={smooth} onChange={(e) => setSmooth(e.target.checked)} />
                  平滑水面
                </label>
                <label>
                  水流方向
                  <select value={flow} onChange={(e) => setFlow(e.target.value)}>
                    <option value="still">静水</option>
                    <option value="east">向右</option>
                    <option value="west">向左</option>
                    <option value="north">向上</option>
                    <option value="south">向下</option>
                  </select>
                </label>
                <label>
                  流速 · {waterSpeed}×
                  <input
                    type="range"
                    min="0"
                    max="3"
                    step="0.1"
                    value={waterSpeed}
                    onChange={(e) => setWaterSpeed(+e.target.value)}
                  />
                </label>
                <label>
                  波幅 · {waves}×
                  <input
                    type="range"
                    min="0"
                    max="2"
                    step="0.1"
                    value={waves}
                    onChange={(e) => setWaves(+e.target.value)}
                  />
                </label>
                <small>水域阻挡角色。动态效果在试玩网页中呈现，引擎包保留静态地面、碰撞和水域数据。</small>
              </>
            )}
            <Rooms key={terrain + split} cells={terrain} size="768x512" split={split} set={setSplit} />
          </>
        )}
        {tool === 'side' && (
          <>
            <label>
              突出墙面的部件
              <input
                maxLength={250}
                value={foreground}
                onChange={(e) => describe(e.target.value)}
                placeholder="例如，店铺招牌和窗台"
              />
            </label>
            <label>
              自发光区域（留空只生成深度图）
              <input
                maxLength={250}
                value={shines}
                onChange={(e) => emit(e.target.value)}
                placeholder="例如，窗内的灯和街边灯笼"
              />
            </label>
          </>
        )}
        {codex && tool !== 'refine' && tool !== 'side' && (
          <label>
            {tool === 'paint' ? '动作描述' : tool === 'styles' ? '场景描述' : '绘制要求'}
            <textarea
              maxLength={1200}
              placeholder={
                tool === 'styles'
                  ? '海风穿过海岸旁的旧集市，石板路上停着木制货车和成堆的草筐。'
                  : '描述外观、材质和细节，保留模板轮廓'
              }
              value={prompt}
              onChange={(e) => write(e.target.value)}
            />
          </label>
        )}
        {['directions', 'turn'].includes(tool) && (
          <div className="row wrap">
            <label>
              模板主色
              <input type="color" value={color} onChange={(e) => tint(e.target.value)} />
            </label>
            {tool === 'turn' ? (
              <>
                <label className="grow">
                  造型
                  <select value={form} onChange={(e) => shape(e.target.value)}>
                    <option value="chest">宝箱</option>
                    <option value="bottle">药水</option>
                    <option value="tower">高塔</option>
                  </select>
                </label>
                <label>
                  旋转角度数
                  <select value={angles} onChange={(e) => spin(+e.target.value)}>
                    {[8, 16, 32].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
              </>
            ) : (
              <label className="row">
                <input type="checkbox" checked={mirror} onChange={(e) => reflect(e.target.checked)} />
                绘制五向，镜像补齐其余三向
              </label>
            )}
          </div>
        )}
        {tool === 'paint' && (
          <>
            <label>
              动作幅度（可选）
              <input
                maxLength={160}
                value={small}
                onChange={(e) => setSmall(e.target.value)}
                placeholder="例如，头部只下沉眼睛到下巴的距离"
              />
              <small>适用于保持站姿的微动。留空使用常规动作。</small>
            </label>
            <label>
              六个关键姿势，每行一个
              <textarea rows={6} value={keys} onChange={(e) => setKeys(e.target.value)} />
            </label>
            <label className="row">
              <input type="checkbox" checked={loop} onChange={(e) => cycle(e.target.checked)} />
              循环动作
            </label>
            {url && (
              <label className="row">
                <input type="checkbox" checked={hands} onChange={(e) => retouch(e.target.checked)} />
                放大修复手部
              </label>
            )}
            {hands && url && (
              <>
                <small>
                  在图上拖动框选一只手，尽量避开衣袖和武器。如未定位到手部，保留原动作并标记质检提示。
                </small>
                <HandArea url={url} box={box} update={mark} />
                <label>
                  手部姿势
                  <input
                    maxLength={150}
                    value={grip}
                    onChange={(e) => grasp(e.target.value)}
                    placeholder="例如，右手紧握木杖，拇指在外"
                  />
                </label>
              </>
            )}
          </>
        )}
        {tool === 'refine' && (
          <>
            <label className="row">
              <input type="checkbox" checked={tween} onChange={(e) => between(e.target.checked)} />
              相邻关键帧之间各补一帧
            </label>
            <label>
              修复帧号
              <select value={frame} onChange={(e) => select(+e.target.value)}>
                {[1, 2, 3, 4, 5, 6].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </label>
            <label>
              局部修复说明
              <textarea
                placeholder="例如，修复右手与剑柄的连接。留空则不修复。"
                maxLength={300}
                value={fix}
                onChange={(e) => mend(e.target.value)}
              />
            </label>
          </>
        )}
        {['props', 'effects'].includes(tool) && (
          <>
            <div className="row">
              <label className="grow">
                行数
                <input
                  type="number"
                  min="1"
                  max="6"
                  value={rows}
                  onChange={(e) => setRows(+e.target.value)}
                />
              </label>
              <label className="grow">
                列数
                <input
                  type="number"
                  min="1"
                  max="6"
                  value={cols}
                  onChange={(e) => setCols(+e.target.value)}
                />
              </label>
            </div>
            {tool === 'effects' ? (
              <>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={unpremultiply}
                    onChange={(e) => correct(e.target.checked)}
                  />
                  还原预乘透明度（仅用于发暗的预乘图集）
                </label>
                <label>
                  目标色板（可选，2 至 16 色，用英文逗号分隔）
                  <input
                    maxLength={150}
                    value={ramp}
                    placeholder="#3f1840,#ce3045,#ffbd35,#fff7b2"
                    onChange={(e) => setRamp(e.target.value)}
                  />
                </label>
              </>
            ) : (
              <label>
                道具名称（可选，每行一个，共 {rows * cols} 个）
                <textarea
                  value={labels}
                  onChange={(e) => list(e.target.value)}
                  placeholder="从左到右，从上到下填写"
                />
              </label>
            )}
          </>
        )}
        {tool === 'styles' && (
          <>
            <label>
              构图
              <select value={view} onChange={(e) => face(e.target.value)}>
                <option value="above">俯视地图</option>
                <option value="side">横版场景</option>
                <option value="stage">舞台</option>
              </select>
            </label>
            <label>
              风格说明，每行一种，共 3 至 6 种
              <textarea rows={7} value={styles} onChange={(e) => compare(e.target.value)} />
            </label>
          </>
        )}
        {tool === 'matte' && (
          <label className="row">
            <input type="checkbox" checked={pixels} onChange={(e) => pixelate(e.target.checked)} />
            同时生成像素角色
          </label>
        )}
        {['matte', 'paint', 'side', 'idle'].includes(tool) && (
          <div className="row">
            <label className="grow">
              背景色
              <select value={key} onChange={(e) => bg(e.target.value)}>
                <option value="auto">透明或品红底</option>
                <option value="green">绿色</option>
                <option value="blue">蓝色</option>
              </select>
            </label>
            {pro && pixels && tool !== 'side' && (
              <label className="grow">
                角色高度（px）
                <input
                  type="number"
                  min="24"
                  max="192"
                  value={height}
                  onChange={(e) => resize(+e.target.value)}
                />
              </label>
            )}
          </div>
        )}
        {pro && pixels && ['paint', 'props', 'matte', 'idle'].includes(tool) && (
          <label>
            色板上限 · {colors} 色
            <input
              type="range"
              min="8"
              max="96"
              step="4"
              value={colors}
              onChange={(e) => limit(+e.target.value)}
            />
          </label>
        )}
        {pro && playback && tool !== 'idle' && (
          <label>
            预览帧率 · {fps} FPS
            <input type="range" min="4" max="24" value={fps} onChange={(e) => speed(+e.target.value)} />
          </label>
        )}
        <small>
          {codex
            ? '本次最多调用 Codex ' + requests + ' 次，失败时不会切换至付费模型。'
            : '在本机处理，不调用生成模型。'}
        </small>
        <Preflight
          issue={issue}
          error={error}
          output={
            title +
            ' · ' +
            (tool === 'idle' ? idle.period / 1000 + ' 秒 / 呼吸 · ' : playback ? fps + ' FPS · ' : '') +
            '图片与资源包'
          }
        />
        {codex && !connected && (
          <button className="link" onClick={() => ctx.go('models')}>
            检查模型
          </button>
        )}
        <button className="btn primary" onClick={submit} disabled={busy || !!issue}>
          {ctx.role === 'viewer'
            ? '仅可查看'
            : busy
              ? '提交中…'
              : codex
                ? '用 Codex 生成'
                : tool === 'refine'
                  ? '检查动作质量'
                  : '开始制作'}
        </button>
      </div>
      <div className="stack">
        {['directions', 'turn'].includes(tool) && (
          <TemplatePreview
            key={form}
            name={tool === 'turn' ? form : 'scout'}
            color={color}
            fps={fps}
            angles={tool === 'turn' ? angles : 4}
          />
        )}
        {url && ['props', 'effects', 'walk'].includes(tool) && (
          <LiveView url={url} cols={tool === 'walk' ? 2 : cols} rows={tool === 'walk' ? 1 : rows} />
        )}
        {tool === 'idle' &&
          recent[0]?.status === 'done' &&
          recent[0].packaged &&
          ctx.assets.some((a) => a.id === recent[0].asset) && (
            <section className="panel stack compact">
              <h3>原角色与待机动画</h3>
              <img
                style={{ width: '100%', imageRendering: 'pixelated' }}
                alt="原角色与待机动画对比"
                src={api('idle-preview/' + recent[0].id)}
              />
              <small>左侧为原角色。请检查右侧动作中的脚底、脸部和循环接缝。</small>
            </section>
          )}
        <section className="panel stack">
          <div className="row between">
            <h3>最近制作</h3>
            <button className="link" onClick={() => ctx.go('library')}>
              打开素材库
            </button>
          </div>
          {!recent.length && <p>此工具还没有制作记录。任务进度、预览和下载会显示在这里。</p>}
          {recent.map((j) => {
            const a = ctx.assets.find((a) => a.id === j.asset)
            return (
              <article key={j.id} className="stack compact">
                <div className="row">
                  {a && (
                    <button className="forge-result checked" onClick={() => ctx.inspect(a)}>
                      <img src={file(a, true)} alt={a.name} />
                    </button>
                  )}
                  <div className="grow">
                    <strong>{j.name}</strong>
                    <small>
                      {clock(j.created)} ·{' '}
                      {j.stage ||
                        (
                          {
                            queued: '排队中',
                            done: '已完成',
                            cancelled: '已取消',
                            failed: '失败',
                            running: '处理中',
                          } as Record<string, string>
                        )[j.status]}
                    </small>
                  </div>
                  {a && (
                    <button className="link" onClick={() => ctx.inspect(a)}>
                      查看成品
                    </button>
                  )}
                </div>
                {j.status === 'done' && a && (tool === 'paint' || tool === 'directions') && (
                  <button
                    className="link"
                    onClick={() =>
                      ctx.launch('atelier', { mode: tool === 'paint' ? 'refine' : 'world', reference: j.id })
                    }
                  >
                    {tool === 'paint' ? '去补帧与修复' : '放入地图试玩'}
                  </button>
                )}
                {j.error && <small className="error">{j.error}</small>}
                {j.packaged ? <Bundle job={j} ctx={ctx} /> : null}
              </article>
            )
          })}
        </section>
      </div>
      {picker && (
        <Dialog title="选择素材" wide close={() => pick(false)}>
          <Gallery ctx={ctx} items={ctx.assets} pick={upload} />
        </Dialog>
      )}
    </div>
  )
}
