import { useState, useRef, useEffect } from 'react'
import { activeProject, request } from './core'

const roles = {
  head: '头部',
  feet: '固定脚底',
  eye: '眨眼 · 单眼',
  hair: '发梢',
  cape: '披风 / 围巾',
  tail: '尾巴',
  piece: '独立部件',
}
type Role = keyof typeof roles
type Region = { role: Role; box: number[]; swing: number; lag: number; root: string }
export const baseIdle = {
  mode: 'local',
  body: 'human',
  period: 2400,
  amount: 70,
  interval: 3,
  act: '',
  head: true,
  feet: true,
  blinkAt: 60,
  regions: [] as Region[],
}
type Idle = typeof baseIdle

export function IdleEditor({
  url,
  settings: s,
  change,
  recipe,
  user,
}: {
  url: string
  settings: Idle
  change: (s: Idle) => void
  recipe: object
  user: string
}) {
  const key = 'ga-idle-' + JSON.stringify([activeProject, user])
  const [saved, setSaved] = useState<{ name: string; config: Idle }[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(key) || '[]')
    } catch {
      return []
    }
  })
  const [template, setTemplate] = useState('')
  const [message, report] = useState('')
  function save(next: typeof saved) {
    try {
      localStorage.setItem(key, JSON.stringify(next))
      setSaved(next)
      report('已更新本机待机模板')
    } catch {
      report('无法保存，请检查浏览器存储空间')
    }
  }
  const [role, pick] = useState<Role>('head')
  const [box, mark] = useState<number[]>([])
  const start = useRef<number[]>([])
  const [preview, show] = useState('')
  const [busy, lock] = useState(false)
  const [error, warn] = useState('')
  const revision = JSON.stringify(recipe)
  const task = useRef(0)
  useEffect(() => {
    task.current++
    lock(false)
    show('')
    warn('')
  }, [revision, url])
  const update = (v: Partial<Idle>) => change({ ...s, ...v })
  const edit = (i: number, patch: Partial<Region>) =>
    update({ regions: s.regions.map((p, j) => (i === j ? { ...p, ...patch } : p)) })
  const point = (e: React.PointerEvent<HTMLDivElement>) => {
    const b = e.currentTarget.getBoundingClientRect()
    return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height].map((n) =>
      Math.max(0, Math.min(n, 1)),
    )
  }
  async function inspect() {
    const id = ++task.current
    lock(true)
    warn('')
    try {
      const result = await request<{ image: string }>('idle-parts', { source: url, recipe })
      if (task.current === id) show(result.image)
    } catch (e) {
      if (task.current === id) warn((e as Error).message)
    } finally {
      if (task.current === id) lock(false)
    }
  }
  const rigid = s.mode === 'rigid'
  const allowed = (r: Role) =>
    !(rigid && ['hair', 'cape', 'tail'].includes(r)) &&
    !(!s.head && ['eye', 'head'].includes(r)) &&
    !(!s.feet && r === 'feet')
  const active = allowed(role) ? role : 'piece'
  return (
    <>
      <details>
        <summary>本机待机模板 · {saved.length}</summary>
        <div className="stack compact">
          <small>
            保存动作设置和相对选区，换用其他角色后请重新检查。模板仅保存在本浏览器的当前用户与项目下。
          </small>
          <label>
            模板名称
            <input
              maxLength={48}
              value={template}
              onChange={(e) => {
                setTemplate(e.target.value)
                report('')
              }}
            />
          </label>
          <button
            className="btn"
            disabled={!template.trim() || saved.some((v) => v.name === template.trim())}
            onClick={() => {
              save([...saved, { name: template.trim(), config: s }])
              setTemplate('')
            }}
          >
            保存待机模板
          </button>
          {saved.map((v, i) => (
            <div key={v.name} className="row between">
              <button
                className="link"
                onClick={() => {
                  change(v.config)
                  report('已应用 ' + v.name)
                }}
              >
                应用 · {v.name}
              </button>
              <button className="link" onClick={() => save(saved.filter((_, j) => i !== j))}>
                移除
              </button>
            </div>
          ))}
          <small role="status">{message}</small>
        </div>
      </details>
      <label>
        待机模式
        <select value={s.mode} onChange={(e) => update({ mode: e.target.value })}>
          <option value="local">本地轻量呼吸</option>
          <option value="breath">Codex 全身呼吸</option>
          <option value="act">高级待机 · 呼吸与特殊动作</option>
          <option value="rigid">刚性部件 · 机械与石像</option>
        </select>
      </label>
      {s.mode !== 'local' && (
        <label>
          角色类型
          <select value={s.body} onChange={(e) => update({ body: e.target.value })}>
            <option value="human">人形</option>
            <option value="animal">四足</option>
            <option value="monster">怪物</option>
            <option value="machine">机械</option>
          </select>
        </label>
      )}
      <label>
        呼吸周期 · {(s.period / 1000).toFixed(1)} 秒
        <input
          type="range"
          min="1000"
          max="5000"
          step="100"
          value={s.period}
          onChange={(e) => update({ period: +e.target.value })}
        />
      </label>
      {rigid && (
        <label>
          部件移动幅度 · {s.amount}%
          <input
            type="range"
            min="30"
            max="100"
            value={s.amount}
            onChange={(e) => update({ amount: +e.target.value })}
          />
        </label>
      )}
      {s.mode === 'act' && (
        <>
          <label>
            特殊动作
            <input
              maxLength={120}
              placeholder="例如，重新握紧手中的剑"
              value={s.act}
              onChange={(e) => update({ act: e.target.value })}
            />
          </label>
          <label>
            每呼吸 {s.interval} 次触发
            <input
              type="range"
              min="1"
              max="5"
              value={s.interval}
              onChange={(e) => update({ interval: +e.target.value })}
            />
          </label>
        </>
      )}
      <div className="row wrap">
        <label>
          <input type="checkbox" checked={s.head} onChange={(e) => update({ head: e.target.checked })} />{' '}
          保持面部
        </label>
        <label>
          <input type="checkbox" checked={s.feet} onChange={(e) => update({ feet: e.target.checked })} />{' '}
          固定脚底
        </label>
      </div>
      <small>
        默认保留主体顶部 30% 和底部 13%。可拖动框选替换默认区域。
        {rigid ? '框选各块装甲，剩下的区域整体移动。' : '每只眼睛分别框选，发梢、披风和尾巴仅框选悬空部分。'}
      </small>
      {url && (
        <>
          <label>
            框选部件
            <select value={active} onChange={(e) => pick(e.target.value as Role)}>
              {(Object.keys(roles) as Role[]).filter(allowed).map((r) => (
                <option key={r} value={r}>
                  {roles[r]}
                </option>
              ))}
            </select>
          </label>
          <div
            className="hand-area idle-area checked"
            onPointerDown={(e) => {
              start.current = point(e)
              e.currentTarget.setPointerCapture(e.pointerId)
            }}
            onPointerMove={(e) => {
              if (!e.currentTarget.hasPointerCapture(e.pointerId) || !start.current.length) return
              const [x, y] = start.current,
                [a, b] = point(e)
              mark([Math.min(x, a), Math.min(y, b), Math.max(x, a), Math.max(y, b)])
            }}
            onPointerCancel={() => mark([])}
            onPointerUp={() => {
              if (box.length && box[2] > box[0] && box[3] > box[1] && s.regions.length < 24)
                update({
                  regions: [
                    ...s.regions,
                    { role: active, box, root: active === 'tail' ? 'right' : 'top', swing: 2, lag: 10 },
                  ],
                })
              mark([])
              start.current = []
            }}
          >
            <img src={url} alt="待机部件框选画布" draggable={false} />
            {[...s.regions.map((p) => p.box), box].map(
              (b, i) =>
                b.length > 0 && (
                  <span
                    key={i}
                    style={{
                      left: b[0] * 100 + '%',
                      top: b[1] * 100 + '%',
                      width: (b[2] - b[0]) * 100 + '%',
                      height: (b[3] - b[1]) * 100 + '%',
                    }}
                  >
                    {i + 1}
                  </span>
                ),
            )}
          </div>
          {s.regions.map((p, i) => (
            <div className="stack compact" key={i}>
              <div className="row between">
                <strong>
                  {i + 1} · {roles[p.role]}
                </strong>
                <button
                  className="link"
                  onClick={() => update({ regions: s.regions.filter((_, j) => i !== j) })}
                >
                  移除部件
                </button>
              </div>
              {['tail', 'hair', 'cape'].includes(p.role) && (
                <>
                  <label>
                    连接位置
                    <select value={p.root} onChange={(e) => edit(i, { root: e.target.value })}>
                      <option value="top">上缘</option>
                      <option value="left">左侧</option>
                      <option value="right">右侧</option>
                      <option value="bottom">下缘</option>
                    </select>
                  </label>
                  <label>
                    摆幅 · {p.swing} px
                    <input
                      type="range"
                      min="1"
                      max="8"
                      value={p.swing}
                      onChange={(e) => edit(i, { swing: +e.target.value })}
                    />
                  </label>
                </>
              )}
              {['tail', 'hair', 'cape', 'piece'].includes(p.role) && (
                <label>
                  延迟 · {Math.round((p.lag * 1000) / 60)} ms
                  <input
                    type="range"
                    min="0"
                    max="30"
                    value={p.lag}
                    onChange={(e) => edit(i, { lag: +e.target.value })}
                  />
                </label>
              )}
            </div>
          ))}
          {s.regions.some((p) => p.role === 'eye') && (
            <label>
              眨眼时刻 · 首次呼吸的 {s.blinkAt}%
              <input
                type="range"
                min="10"
                max="90"
                value={s.blinkAt}
                onChange={(e) => update({ blinkAt: +e.target.value })}
              />
            </label>
          )}
          <button className="btn" disabled={busy} onClick={inspect}>
            {busy ? '分析中…' : '本地检查部件'}
          </button>
          {error && <small role="alert">{error}</small>}
          {preview && <img alt="待机部件颜色分区" style={{ maxWidth: '100%' }} src={preview} />}
        </>
      )}
    </>
  )
}
