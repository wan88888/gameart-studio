import { useEffect, useRef, useState } from 'react'
import { api, request } from './core'
import { Maximize2, RotateCcw } from 'lucide-react'

export function LiveView({
  url,
  original,
  cols = 1,
  rows = 1,
}: {
  url: string
  original?: string
  cols?: number
  rows?: number
}) {
  const box = useRef<HTMLDivElement>(null)
  const [zoom, scale] = useState(1),
    [grid, toggle] = useState(false),
    [compare, split] = useState(!!original)
  const [offset, pan] = useState([0, 0]),
    [full, enlarge] = useState(false)
  const drag = useRef([0, 0])
  function reset() {
    scale(1)
    pan([0, 0])
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') enlarge(false)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
  return (
    <div className={'live-view ' + (full ? 'immersive' : '')} ref={box}>
      <div className="row wrap live-toolbar">
        {original && (
          <button className={'btn ' + (compare ? 'selected' : '')} onClick={() => split(!compare)}>
            左右对比
          </button>
        )}
        <button
          className={'btn ' + (grid ? 'selected' : '')}
          aria-pressed={grid}
          onClick={() => toggle(!grid)}
        >
          像素网格
        </button>
        <button className="icon" aria-label="缩小画布" onClick={() => scale(Math.max(0.25, zoom / 2))}>
          −
        </button>
        <small>{zoom * 100}%</small>
        <button className="icon" aria-label="放大画布" onClick={() => scale(Math.min(32, zoom * 2))}>
          ＋
        </button>
        <button className="icon" aria-label="重置画布" onClick={reset}>
          <RotateCcw />
        </button>
        <button className="icon" aria-label={full ? '退出全屏' : '全屏查看'} onClick={() => enlarge(!full)}>
          <Maximize2 />
        </button>
      </div>
      <div
        className="live-panes"
        onPointerDown={(e) => {
          drag.current = [e.clientX - offset[0], e.clientY - offset[1]]
          e.currentTarget.setPointerCapture(e.pointerId)
        }}
        onPointerMove={(e) => {
          if (e.currentTarget.hasPointerCapture(e.pointerId))
            pan([e.clientX - drag.current[0], e.clientY - drag.current[1]])
        }}
      >
        {compare && original && <Pane url={original} label="原图" zoom={zoom} offset={offset} grid={grid} />}
        <Pane
          url={url}
          label={original ? '处理后' : '预览'}
          zoom={zoom}
          offset={offset}
          grid={grid}
          cols={cols}
          rows={rows}
        />
      </div>
      <small>拖动画布平移，放大后查看单个像素。{cols * rows > 1 ? '橙色线为切分边界。' : ''}</small>
    </div>
  )
}
function Pane({
  url,
  label,
  zoom,
  grid,
  offset,
  cols = 1,
  rows = 1,
}: {
  url: string
  label: string
  zoom: number
  grid: boolean
  offset: number[]
  cols?: number
  rows?: number
}) {
  const [[w, h], measure] = useState([1, 1])
  return (
    <div className="live-pane checked">
      <div
        className="live-bitmap"
        style={{
          width: 'min(96%, ' + (380 * w) / h + 'px)',
          aspectRatio: w + '/' + h,
          transform: 'translate(' + offset[0] + 'px,' + offset[1] + 'px) scale(' + zoom + ')',
        }}
      >
        <img
          draggable={false}
          alt={label}
          src={url}
          onLoad={(e) => measure([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])}
        />
        {grid && (
          <div
            className="pixel-lines"
            style={
              {
                backgroundSize: 100 / w + '% ' + 100 / h + '%',
                '--stroke': 0.7 / zoom + 'px',
              } as React.CSSProperties
            }
          />
        )}
        {cols * rows > 1 && (
          <div
            className="grid-lines"
            style={{
              backgroundSize:
                (Math.floor(w / cols) / w) * 100 + '% ' + (Math.floor(h / rows) / h) * 100 + '%',
            }}
          />
        )}
      </div>
      <small>
        {label} · {w} × {h}
      </small>
    </div>
  )
}

export function TemplatePreview({
  name,
  color,
  fps,
  angles,
}: {
  name: string
  color: string
  fps: number
  angles: number
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [sheet, load] = useState<HTMLImageElement>(),
    [error, warn] = useState(false)
  const [playing, play] = useState(true)
  useEffect(() => {
    let live = true
    const im = new Image()
    im.onload = () => {
      if (live) load(im)
    }
    im.onerror = () => {
      if (live) warn(true)
    }
    im.src = api('samples/' + name)
    return () => {
      live = false
    }
  }, [name])
  useEffect(() => {
    const node = canvas.current
    if (!node || !sheet) return
    const frames = name === 'scout' ? 4 : 16
    const w = sheet.width / frames,
      h = sheet.height
    const stage = document.createElement('canvas')
    stage.width = sheet.width
    stage.height = h
    const ctx = stage.getContext('2d')!
    ctx.drawImage(sheet, 0, 0)
    const image = ctx.getImageData(0, 0, stage.width, h),
      d = image.data
    const rgb = [1, 3, 5].map((p) => parseInt(color.slice(p, p + 2), 16))
    for (let i = 0; i < d.length; i += 4) {
      if (d[i + 2] > d[i] + 45 && d[i + 1] > d[i] + 25) {
        const light = d[i + 2] / 187
        for (let j = 0; j < 3; j++) d[i + j] = rgb[j] * light
      }
    }
    ctx.putImageData(image, 0, 0)
    node.width = w
    node.height = h
    const draw = node.getContext('2d')!
    let step = 0
    function tick() {
      const i = Math.floor(((step++ % angles) * frames) / angles)
      draw.clearRect(0, 0, w, h)
      draw.drawImage(stage, i * w, 0, w, h, 0, 0, w, h)
    }
    tick()
    if (!playing) return
    const timer = setInterval(tick, 1000 / fps)
    return () => clearInterval(timer)
  }, [sheet, color, fps, angles, name, playing])
  return (
    <div className="panel stack compact">
      <div className="row between">
        <h3>实时示意</h3>
        <button className="link" onClick={() => play(!playing)}>
          {playing ? '暂停示意' : '播放示意'}
        </button>
      </div>
      <div className="forge-sample">
        {error ? <small>示例载入失败，请刷新页面</small> : <canvas ref={canvas} aria-label="模板实时配色" />}
      </div>
      <small>
        主色 {color} · {fps} FPS · 本地模板示意，实际细节以成品为准。
      </small>
    </div>
  )
}

export function ParticlePreview({
  view,
  color,
  intensity,
  prompt,
}: {
  view: string
  color: string
  intensity: number
  prompt: string
}) {
  const [data, setData] = useState<{ source: string; cols: number; rows: number; count: number }>()
  const [playing, toggle] = useState(true),
    [frame, show] = useState(0),
    [message, status] = useState('')
  useEffect(() => {
    let current = true
    status('正在渲染…')
    const timer = setTimeout(() => {
      request<typeof data>('effect-preview', { view, color, intensity, prompt: prompt.trim().slice(0, 1200) })
        .then((d) => {
          if (current) {
            setData(d)
            show(0)
            status('')
          }
        })
        .catch((e) => {
          if (current) status(e.message)
        })
    }, 300)
    return () => {
      clearTimeout(timer)
      current = false
    }
  }, [view, color, intensity, prompt])
  useEffect(() => {
    if (!data || !playing) return
    const timer = setInterval(() => show((i) => (i + 1) % data.count), 50)
    return () => clearInterval(timer)
  }, [data, playing])
  return (
    <section className="panel stack compact">
      <div className="row between">
        <h3>粒子实时预览</h3>
        <button className="link" onClick={() => toggle(!playing)}>
          {playing ? '暂停播放' : '继续播放'}
        </button>
      </div>
      {data && (
        <div className="spark-stage">
          <div
            aria-label="粒子动画"
            style={{
              backgroundImage: 'url(' + data.source + ')',
              backgroundSize: data.cols * 100 + '% ' + data.rows * 100 + '%',
              backgroundPosition:
                ((frame % data.cols) * 100) / Math.max(1, data.cols - 1) +
                '% ' +
                (Math.floor(frame / data.cols) * 100) / Math.max(1, data.rows - 1) +
                '%',
            }}
          />
        </div>
      )}
      <small>{message || '本地渲染 · 20 FPS · ' + (frame + 1) + ' / ' + data?.count}</small>
    </section>
  )
}
