import { useState } from 'react'
import { type Asset, type Timing, request, download } from './core'

export function sequence(n: number, policy: Timing['policy']) {
  const cells = Array.from({ length: n }, (_, i) => i)
  return policy === 'pingpong' ? cells.concat(cells.slice(1, -1).reverse()) : cells
}

export function cellAt(a: Asset, elapsed: number, fps: number) {
  if (!a.timing) return Math.floor((elapsed * fps) / 1000) % a.count
  const { durationsMs: ms, policy } = a.timing
  const order = sequence(a.count, policy)
  const length = order.reduce((sum, i) => sum + ms[i], 0)
  let at = (elapsed * fps) / a.fps
  if (policy !== 'oneshot') at %= length
  for (const i of order) if ((at -= ms[i]) < 0) return i
  return order[order.length - 1]
}

export function MotionReport({ asset }: { asset: Asset }) {
  const [data, set] = useState<{ facts: Record<string, number>; image: string }>()
  const [busy, lock] = useState(false)
  const [error, warn] = useState('')
  async function check() {
    lock(true)
    warn('')
    try {
      set(await request('assets/' + asset.id + '/motion'))
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <div className="stack compact">
      {!data && (
        <button className="btn" disabled={busy} onClick={check}>
          {busy ? '测量中…' : '动画质检 · 生成运动热力图'}
        </button>
      )}
      {error && <small role="alert">{error}</small>}
      {data && (
        <>
          <img
            style={{ maxWidth: '100%', imageRendering: 'pixelated' }}
            alt="首帧与运动热力图"
            src={data.image}
          />
          <strong>
            运动像素占比 {data.facts.everMoves}% · 上 {data.facts.upper}% / 中 {data.facts.middle}% / 下{' '}
            {data.facts.lower}%
          </strong>
          <small>
            左侧为首帧，右侧越亮表示变化越频繁。按首尾相接比较，半透明按 50% 阈值处理。
            {data.facts.lower < 20 && '下部变化较少，请结合动作检查腿部是否僵硬。'}
          </small>
          <button className="link" onClick={() => download(data.image, asset.name + '-运动热力图.png')}>
            下载热力图
          </button>
        </>
      )}
    </div>
  )
}
