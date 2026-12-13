import { useEffect, useRef, useState } from 'react'
import { FlipHorizontal2, Crosshair } from 'lucide-react'

type Props = { url: string; fw: number; fh: number; cols: number; frame: number }
export function SpritePreview({ url, fw, fh, cols, frame }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const draw = useRef<() => void>(() => {})
  const [flip, mirror] = useState(false)
  const [zoom, scale] = useState(1)
  const [pivot, toggle] = useState(false)
  const [failed, fail] = useState(false)
  const current = useRef({ frame, flip, zoom })
  useEffect(() => {
    current.current = { frame, flip, zoom }
    draw.current()
  }, [frame, flip, zoom])
  useEffect(() => {
    let live = true
    let cleanup = () => {}
    fail(false)
    async function init() {
      const img = new Image()
      img.src = url
      const [{ mount }] = await Promise.all([import('./renderSprite'), img.decode()])
      if (!live) return
      const view = await mount(img, fw, fh, cols)
      if (!live) {
        view.destroy()
        return
      }
      cleanup = view.destroy
      draw.current = () => view.draw(current.current)
      draw.current()
      host.current?.replaceChildren(view.canvas)
    }
    init().catch(() => {
      if (live) fail(true)
    })
    return () => {
      live = false
      draw.current = () => {}
      cleanup()
    }
  }, [url, fw, fh, cols])
  return (
    <div className="sprite-view">
      <div
        ref={host}
        className={'frame' + (pivot ? ' show-pivot' : '')}
        style={{ aspectRatio: fw + '/' + fh, width: 'min(90%, ' + (375 * fw) / fh + 'px)' }}
      />
      {failed && <small role="alert">预览初始化失败，请重新载入图集。</small>}
      <div className="sprite-options">
        <button
          className={'icon ' + (flip ? 'selected' : '')}
          aria-label="水平翻转"
          aria-pressed={flip}
          title="水平翻转"
          onClick={() => mirror(!flip)}
        >
          <FlipHorizontal2 />
        </button>
        <button
          className={'icon ' + (pivot ? 'selected' : '')}
          aria-label="显示中心线"
          aria-pressed={pivot}
          title="显示中心线"
          onClick={() => toggle(!pivot)}
        >
          <Crosshair />
        </button>
        <select aria-label="预览缩放" value={zoom} onChange={(e) => scale(+e.target.value)}>
          {[0.5, 1, 1.5, 2, 3].map((v) => (
            <option value={v} key={v}>
              {v * 100}%
            </option>
          ))}
        </select>
      </div>
    </div>
  )
}
