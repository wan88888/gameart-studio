import { useEffect, useState } from 'react'
import { ClipboardCheck, ChevronDown } from 'lucide-react'
import { request, type Job } from './core'

type Verdict = 'pending' | 'accepted' | 'revise'
type Review = { note: string; verdict: Verdict }
type Workflow = {
  guides: { skill: string; rules: { section: string; review: string }[] }[]
  steps: { skill: string; tool: string; step: string; status: string }[]
  findings: { file: string; check: { id: string; status: string; value: unknown; threshold: unknown } }[]
  review: Review | null
}
const verdicts = { pending: '待人工确认', accepted: '已确认', revise: '需修改' }
export function ProductionReview({
  job,
  refresh,
  readonly,
}: {
  readonly: boolean
  job: Job
  refresh: () => Promise<void>
}) {
  const [record, setRecord] = useState<Workflow | null>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    request<Workflow | null>('workflow/' + job.id)
      .then((data) => {
        if (!live) return
        setRecord(data)
        setNote(data?.review?.note || '')
      })
      .catch(() => {
        if (live) setError('无法读取生产记录')
      })
    return () => {
      live = false
    }
  }, [job.id])
  async function decide(verdict: Verdict) {
    if (!record) return
    setBusy(true)
    setError('')
    try {
      const review = await request<Review>('review', { id: job.id, verdict, note })
      setRecord({ ...record, review })
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  if (!record) return error ? <small className="error">{error}</small> : null
  const state = record.review?.verdict || 'pending'
  return (
    <details className="review">
      <summary>
        <ClipboardCheck />
        生产记录与审核
        <span className={state === 'accepted' ? 'done' : state === 'revise' ? 'failed' : ''}>
          {verdicts[state]}
        </span>
        <ChevronDown />
      </summary>
      <div className="stack compact">
        <h3>执行步骤</h3>
        <ol>
          {record.steps.map((s, i) => (
            <li key={i}>
              {s.skill} / {s.tool} {s.step}
            </li>
          ))}
        </ol>
        {record.findings.length > 0 && (
          <>
            <h3 className="error">质检提示 · {record.findings.length} 项</h3>
            {job.kind === 'effect' && (
              <small>原脚本含角色头身比和躯干检测。粒子特效请重点检查边缘裁切、节奏与消散效果。</small>
            )}
            {record.findings.map(({ file, check }, i) => (
              <details key={i}>
                <summary>
                  {check.status.toUpperCase()} · {check.id}
                </summary>
                <small>{file}</small>
                <pre>{JSON.stringify(check, null, 2)}</pre>
              </details>
            ))}
          </>
        )}
        <h3>人工检查</h3>
        <ul>
          {record.guides.flatMap((g) => g.rules.map((r) => <li key={g.skill + r.section}>{r.review}</li>))}
        </ul>
        <textarea
          readOnly={readonly}
          value={note}
          maxLength={400}
          rows={2}
          placeholder="填写审核意见（可选）"
          onChange={(e) => setNote(e.target.value)}
        />
        {error && <small className="error">{error}</small>}
        <div className="row wrap">
          <button className="btn primary" disabled={busy || readonly} onClick={() => decide('accepted')}>
            确认采用
          </button>
          <button className="btn" disabled={busy || readonly} onClick={() => decide('revise')}>
            标记需修改
          </button>
          {state !== 'pending' && (
            <button className="link" disabled={busy || readonly} onClick={() => decide('pending')}>
              撤销审核
            </button>
          )}
        </div>
        <small>审核意见随当前版本的资源包导出，保留原始质检结果。</small>
      </div>
    </details>
  )
}
