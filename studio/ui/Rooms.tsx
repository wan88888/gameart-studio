import { useState } from 'react'
import { request } from './core'

type Report = { status: string; placed: number; image: string; warnings: string[]; problems: string[] }
export function Rooms({
  cells,
  size,
  split,
  set,
}: {
  cells: string
  size: string
  split: number
  set: (n: number) => void
}) {
  const [report, show] = useState<Report>()
  const [busy, lock] = useState(false)
  const [error, warn] = useState('')
  async function check() {
    lock(true)
    warn('')
    try {
      show(await request<Report>('check-rooms', { cells, size, split }))
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <div className="stack compact">
      <label>
        地图分块
        <select value={split} onChange={(e) => set(+e.target.value)}>
          <option value="0">整张地图</option>
          <option value="2">2 × 2 · 四块</option>
          <option value="4">4 × 4 · 十六块</option>
        </select>
      </label>
      {!!split && (
        <>
          <small>相邻两侧都能通过的格子会合并成通道。资源包含各分块 PNG、通道数据和检查图。</small>
          <button disabled={busy} className="btn" onClick={check}>
            {busy ? '正在检查…' : '检查分块连通性'}
          </button>
          {error && <small role="alert">{error}</small>}
          {report && (
            <>
              <strong>
                {report.placed} 个分块 ·{' '}
                {report.status === 'fail'
                  ? '存在无法到达的分块或通道'
                  : report.status === 'warn'
                    ? '有通行提示'
                    : '连通检查通过'}
              </strong>
              <img alt="分块通道检查图" src={report.image} style={{ maxWidth: '100%' }} />
              {[...report.problems, ...report.warnings].map((p, i) => (
                <small key={i} style={{ overflowWrap: 'anywhere' }}>
                  {p}
                </small>
              ))}
            </>
          )}
        </>
      )}
    </div>
  )
}
