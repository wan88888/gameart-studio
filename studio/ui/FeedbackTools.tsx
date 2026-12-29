import { useState } from 'react'
import { file, request, type Asset, type Context, type Job } from './core'
import type { Draft, Feedback, Mark } from './catalog'

export async function reuse(ctx: Context, job: Job, asset?: Asset) {
  try {
    const seed = await request<Draft>('jobs/' + job.id + '/settings')
    const events = asset ? ctx.feedback[asset.id] || [] : []
    const feedback = events
      .filter((e) => e.note)
      .map(
        (e) =>
          (e.mark
            ? '第 ' +
              e.mark.frame +
              ' 帧（横向 ' +
              Math.round(100 * e.mark.x) +
              '%，纵向 ' +
              Math.round(100 * e.mark.y) +
              '%）· '
            : '') + e.note,
      )
      .join('\n')
    ctx.launch(job.mode === 'atelier' ? 'atelier' : job.kind, { ...seed, revisionOf: asset?.id, feedback })
  } catch (e) {
    ctx.notify((e as Error).message)
  }
}
type Patch = Mark & { color: string; radius: number }
export function Markup({
  ctx,
  a,
  mark,
  place,
  events,
}: {
  ctx: Context
  a: Asset
  mark?: Mark
  place: (m?: Mark) => void
  events: Feedback[]
}) {
  const [current, select] = useState(1),
    [repair, paint] = useState(false),
    [color, tint] = useState('#f57839')
  const [dots, draw] = useState<Patch[]>([]),
    [size, resize] = useState(3),
    [erase, toggle] = useState(false)
  const [busy, lock] = useState(false),
    [error, warn] = useState('')
  const frame = mark?.frame || current
  const w = Math.floor(a.width / a.cols),
    h = Math.floor(a.height / a.rows)
  function change(n: number) {
    select(n)
    place(undefined)
  }
  async function save() {
    lock(true)
    try {
      const fresh = await request<{ id: string }>('assets/' + a.id + '/repair', { dots })
      await ctx.refresh()
      draw([])
      paint(false)
      ctx.inspect({ ...a, id: fresh.id })
      ctx.notify('修补已另存为新版本')
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const points = events.map((e) => e.mark).filter((m): m is Mark => !!m && m.frame === frame)
  return (
    <div className="stack compact mark-tool">
      <div className="row between wrap">
        <strong>{a.count > 1 ? '逐帧批注' : '位置批注'}</strong>
        {a.count > 1 && (
          <div className="row">
            <button className="link" onClick={() => change(frame === 1 ? a.count : frame - 1)}>
              上一帧
            </button>
            <span>
              第 {frame} / {a.count} 帧
            </span>
            <button className="link" onClick={() => change((frame % a.count) + 1)}>
              下一帧
            </button>
          </div>
        )}
      </div>
      {a.count > 1 && (
        <input
          type="range"
          min="1"
          max={a.count}
          aria-label="批注帧号"
          value={frame}
          onChange={(e) => change(+e.target.value)}
        />
      )}
      <button
        className="mark-frame checked"
        aria-label="点击画面批注"
        style={{ aspectRatio: w + '/' + h, width: 'min(100%, ' + (260 * w) / h + 'px)' }}
        onClick={(e) => {
          const b = e.currentTarget.getBoundingClientRect()
          const p = {
            frame,
            x: Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)),
            y: Math.min(1, Math.max(0, (e.clientY - b.top) / b.height)),
          }
          if (repair) {
            if (dots.length < 512) draw([...dots, { ...p, color: erase ? 'erase' : color, radius: size }])
          } else place(p)
        }}
      >
        <img
          draggable={false}
          alt=""
          src={file(a)}
          style={{
            position: 'absolute',
            width: (a.width / w) * 100 + '%',
            height: (a.height / h) * 100 + '%',
            maxWidth: 'none',
            maxHeight: 'none',
            left: -((frame - 1) % a.cols) * 100 + '%',
            top: -Math.floor((frame - 1) / a.cols) * 100 + '%',
          }}
        />
        {dots
          .filter((d) => d.frame === frame)
          .map((d, i) => (
            <i
              key={i}
              style={{
                left: d.x * 100 + '%',
                top: d.y * 100 + '%',
                width: ((2 * d.radius + 1) / w) * 100 + '%',
                height: ((2 * d.radius + 1) / h) * 100 + '%',
                background: d.color === 'erase' ? '#eee' : d.color,
              }}
            />
          ))}
        {points.map((p, i) => (
          <b key={i} style={{ left: p.x * 100 + '%', top: p.y * 100 + '%' }} />
        ))}
        {mark && <b className="selected-pin" style={{ left: mark.x * 100 + '%', top: mark.y * 100 + '%' }} />}
      </button>
      {ctx.role !== 'viewer' && (
        <>
          <div className="row wrap">
            <small>
              {mark
                ? '已定位第 ' +
                  frame +
                  ' 帧 · ' +
                  Math.min(w - 1, Math.floor(mark.x * w)) +
                  ', ' +
                  Math.min(h - 1, Math.floor(mark.y * h))
                : '点击选定位置后填写审核意见'}
            </small>
            {mark && (
              <button className="link" onClick={() => change(frame)}>
                清除定位
              </button>
            )}
            <button
              className="link"
              onClick={() => {
                select(frame)
                paint(!repair)
              }}
            >
              {repair ? '返回批注' : '局部修补'}
            </button>
          </div>
          {repair && (
            <div className="stack compact">
              <small>在当前帧点绘修补，灰色表示擦除范围。保存后保留原始图集与旧版本。</small>
              <div className="row wrap">
                <input
                  aria-label="修补颜色"
                  type="color"
                  value={color}
                  onChange={(e) => tint(e.target.value)}
                />
                <label className="row">
                  <input type="checkbox" checked={erase} onChange={(e) => toggle(e.target.checked)} />
                  擦除
                </label>
                <button className="link" disabled={!dots.length} onClick={() => draw(dots.slice(0, -1))}>
                  撤销
                </button>
              </div>
              <label>
                笔刷半径 · {size} px
                <input type="range" min="0" max="32" value={size} onChange={(e) => resize(+e.target.value)} />
              </label>
              <button className="btn" disabled={busy || !dots.length} onClick={save}>
                保存修补新版本 · {dots.length}/512
              </button>
              {error && <small className="error">{error}</small>}
            </div>
          )}
        </>
      )}
    </div>
  )
}
