import { useEffect, useRef, useState } from 'react'
import { cellAt } from './Timing'
import { blank, editRecipe, type Layer } from './catalog'
import { download, file, kinds, request, type Context } from './core'

export function Stage({ ctx }: { ctx: Context }) {
  const [scene, edit] = useState(blank('stage')),
    [active, select] = useState(0),
    [playing, play] = useState(true),
    [busy, lock] = useState(false),
    [ready, loaded] = useState(false),
    [error, warn] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null),
    time = useRef(0)
  const layers = scene.layers,
    layer = layers[active]
  const presets = ctx.presets.filter((p) => p.kind === 'stage')
  const get = (l: Layer) => ctx.assets.find((a) => a.id === l.asset)
  const sources = JSON.stringify(layers.map((l) => get(l) || null))
  const images = useRef<HTMLImageElement[]>([])
  useEffect(() => {
    let live = true
    loaded(false)
    warn('')
    const refs = layers.map((l) => {
      const im = new Image(),
        a = get(l)
      if (a) im.src = file(a)
      return im
    })
    Promise.all(refs.map((i) => i.decode()))
      .then(() => {
        if (live) {
          images.current = refs
          loaded(true)
        }
      })
      .catch(() => {
        if (live) warn('部分素材已移除或无法载入，请移除对应图层。')
      })
    return () => {
      live = false
    }
  }, [sources])
  useEffect(() => {
    const c = canvas.current!,
      g = c.getContext('2d')!
    g.clearRect(0, 0, c.width, c.height)
    if (!ready || !layers.length || images.current.length !== layers.length) return
    let last = performance.now(),
      raf = 0
    function render(now: number) {
      if (playing) time.current += now - last
      last = now
      g.clearRect(0, 0, c.width, c.height)
      layers.forEach((l, i) => {
        const a = get(l),
          im = images.current[i]
        if (!a || !im) return
        const n = cellAt(a, time.current, l.fps),
          w = im.width / a.cols,
          h = im.height / a.rows
        const ratio = (a.kind === 'scene' ? Math.max : Math.min)(c.width / w, c.height / h) * l.scale
        g.save()
        g.imageSmoothingEnabled = false
        g.globalAlpha = l.opacity
        g.translate(l.x * c.width, l.y * c.height)
        g.scale(l.flip ? -1 : 1, 1)
        g.drawImage(
          im,
          (n % a.cols) * w,
          Math.floor(n / a.cols) * h,
          w,
          h,
          (-w * ratio) / 2,
          (-h * ratio) / 2,
          w * ratio,
          h * ratio,
        )
        g.restore()
      })
      if (playing && layers.some((l) => (get(l)?.count || 0) > 1)) raf = requestAnimationFrame(render)
    }
    render(last)
    return () => cancelAnimationFrame(raf)
  }, [ready, layers, playing, sources])
  function add(id: string) {
    const a = ctx.assets.find((a) => a.id === id)
    if (!a || layers.length >= 10) return
    const back = a.kind === 'scene'
    const foreground = layers.filter((l) => get(l)?.kind !== 'scene').length
    const positions = [
      [0.5, 0.65],
      [0.2, 0.68],
      [0.8, 0.68],
      [0.35, 0.26],
      [0.65, 0.26],
      [0.08, 0.28],
      [0.92, 0.28],
      [0.35, 0.85],
      [0.65, 0.85],
      [0.5, 0.45],
    ]
    const [x, y] = back ? [0.5, 0.5] : positions[foreground]
    const next = {
      asset: id,
      x,
      y,
      scale: back ? 1 : a.kind === 'item' ? 0.18 : 0.5,
      flip: false,
      fps: Math.max(1, Math.min(30, a.fps || 10)),
      opacity: 1,
    }
    edit({ ...scene, layers: back ? [next, ...layers] : [...layers, next] })
    select(back ? 0 : layers.length)
  }
  function change(p: Partial<Layer>) {
    edit({ ...scene, layers: layers.map((l, i) => (i === active ? { ...l, ...p } : l)) })
  }
  function move(d: number) {
    const list = [...layers]
    list.splice(active, 1)
    if (d) list.splice(active + d, 0, layer)
    edit({ ...scene, layers: list })
    select(Math.max(0, Math.min(active + d, list.length - 1)))
  }
  function point(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!layer) return
    const r = e.currentTarget.getBoundingClientRect(),
      clamp = (n: number) => Math.min(1, Math.max(n, 0))
    change({ x: clamp((e.clientX - r.left) / r.width), y: clamp((e.clientY - r.top) / r.height) })
  }
  async function save(remove = false) {
    if (remove && !confirm('删除此组合预览？原素材会保留。')) return
    lock(true)
    try {
      if (remove) {
        await request('presets/' + scene.id, { version: scene.version, action: 'delete' })
        edit(blank('stage'))
        select(0)
      } else {
        const { id } = await request<{ id: string }>('presets', scene)
        edit({ ...scene, id, version: scene.version + 1 })
      }
      await ctx.refresh()
      ctx.notify(remove ? '组合已删除' : '组合已保存')
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <>
      <div className="page-head row between">
        <h1>组合预览</h1>
        <select
          aria-label="打开组合"
          className="stage-select"
          value={scene.id}
          onChange={(e) => {
            const s = presets.find((p) => p.id === e.target.value)
            edit(s ? editRecipe(s) : blank('stage'))
            select(0)
            time.current = 0
          }}
        >
          <option value="">新建组合</option>
          {presets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} · v{p.version}
            </option>
          ))}
        </select>
      </div>
      <div className="stage-grid">
        <section className="panel stack">
          <div className="row between">
            <h2>游戏画面</h2>
            <small>1280 × 720</small>
          </div>
          <div className="stage-frame">
            <canvas
              ref={canvas}
              width="1280"
              height="720"
              aria-label="组合画面"
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId)
                point(e)
              }}
              onPointerMove={(e) => {
                if (e.currentTarget.hasPointerCapture(e.pointerId)) point(e)
              }}
            />
            {!layers.length && <span>添加场景、角色、道具或特效</span>}
          </div>
          {error && <small className="error">{error}</small>}
          <div className="row wrap">
            <button className="btn" onClick={() => play(!playing)}>
              {playing ? '暂停播放' : '继续播放'}
            </button>
            <button
              className="btn"
              disabled={!ready || !layers.length}
              onClick={() => download(canvas.current!.toDataURL(), (scene.name || '组合预览') + '.png')}
            >
              导出当前画面
            </button>
          </div>
          <small>
            先选中图层，再在画布上拖动定位。场景自动置底。每层独立循环播放，保存时固定所选素材版本。
          </small>
          <label>
            组合名称
            <input
              maxLength={48}
              value={scene.name}
              onChange={(e) => edit({ ...scene, name: e.target.value })}
            />
          </label>
          {ctx.role !== 'viewer' && (
            <div className="row">
              <button
                className="btn primary"
                disabled={busy || !ready || !scene.name.trim() || !layers.length}
                onClick={() => save()}
              >
                保存组合
              </button>
              {scene.id && (
                <button className="link" disabled={busy} onClick={() => save(true)}>
                  删除组合
                </button>
              )}
            </div>
          )}
        </section>
        <section className="panel stack">
          <h2>图层 · {layers.length}/10</h2>
          <select
            aria-label="添加图层"
            value=""
            disabled={layers.length >= 10}
            onChange={(e) => add(e.target.value)}
          >
            <option value="">＋ 添加项目素材</option>
            {ctx.assets.map((a) => (
              <option key={a.id} value={a.id}>
                {kinds[a.kind]} · {a.name} · v{a.version}
              </option>
            ))}
          </select>
          <div className="stack compact">
            {layers
              .map((l, i) => {
                const a = get(l)
                return (
                  <button
                    className={'stage-layer row ' + (active === i ? 'chosen' : '')}
                    key={i}
                    onClick={() => select(i)}
                  >
                    {a && <img className="mini-art" src={file(a, true)} alt="" />}
                    {a?.name || '素材不可用'}
                  </button>
                )
              })
              .reverse()}
          </div>
          {layer && (
            <>
              <div className="row wrap">
                <button className="btn" disabled={active === layers.length - 1} onClick={() => move(1)}>
                  上移
                </button>
                <button className="btn" disabled={!active} onClick={() => move(-1)}>
                  下移
                </button>
                <button className="link" onClick={() => move(0)}>
                  移除
                </button>
              </div>
              <label>
                缩放 · {Math.round(layer.scale * 100)}%
                <input
                  type="range"
                  min="5"
                  max="400"
                  value={layer.scale * 100}
                  onChange={(e) => change({ scale: +e.target.value / 100 })}
                />
              </label>
              <label>
                不透明度 · {Math.round(layer.opacity * 100)}%
                <input
                  type="range"
                  min="0"
                  max="100"
                  value={layer.opacity * 100}
                  onChange={(e) => change({ opacity: +e.target.value / 100 })}
                />
              </label>
              {(get(layer)?.count || 0) > 1 && (
                <label>
                  帧率 · {layer.fps} FPS
                  <input
                    type="range"
                    min="1"
                    max="30"
                    value={layer.fps}
                    onChange={(e) => change({ fps: +e.target.value })}
                  />
                </label>
              )}
              <label className="row">
                <input
                  type="checkbox"
                  checked={layer.flip}
                  onChange={(e) => change({ flip: e.target.checked })}
                />
                水平翻转
              </label>
            </>
          )}
        </section>
      </div>
    </>
  )
}
