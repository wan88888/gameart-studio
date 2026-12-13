import { useEffect, useState } from 'react'
import { ClipboardCheck, ChevronDown } from 'lucide-react'
import { request, type Job } from './core'

type Workflow = {
  generation?: { route: string; model: string; estimateUsd: number | null; durationUsed?: number }
  guides: { skill: string; rules: { section: string; review: string }[] }[]
  steps: { skill: string; tool: string; step: string; status: string }[]
  findings: { file: string; check: { id: string; status: string; value: unknown; threshold: unknown } }[]
}
const verdicts = { submitted: '审核中', pending: '待人工确认', accepted: '已确认', revise: '需修改' }
export function ProductionReview({ job, children }: { job: Job; children: import('react').ReactNode }) {
  const [record, setRecord] = useState<Workflow | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    request<Workflow | null>('workflow/' + job.id)
      .then((data) => {
        if (!live) return
        setRecord(data)
      })
      .catch(() => {
        if (live) setError('无法读取生产记录')
      })
    return () => {
      live = false
    }
  }, [job.id])
  if (!record)
    return (
      <>
        {error && <small className="error">{error}</small>}
        {children}
      </>
    )
  const state = job.verdict || 'pending'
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
        {record.generation && (
          <div>
            <h3>模型回执</h3>
            <small>
              {record.generation.route} · {record.generation.model}
            </small>
            {job.paid && (
              <small>
                {record.generation.durationUsed ? record.generation.durationUsed + ' 秒 · ' : ''}
                {record.generation.estimateUsd == null
                  ? '暂无价格估算'
                  : '估算 $' + record.generation.estimateUsd}
                ，实际费用以供应商账单为准。
              </small>
            )}
          </div>
        )}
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
        {children}
      </div>
    </details>
  )
}
