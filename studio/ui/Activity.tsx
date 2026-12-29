import { useEffect, useRef, useState } from 'react'
import { api, type Job, type Context, Dialog, request } from './core'
import { reuse } from './FeedbackTools'

export function useCompletion(jobs: Job[], notify: Context['notify']) {
  const prior = useRef<Map<string, string>>(new Map())
  useEffect(() => {
    const ended = jobs.filter(
      (j) =>
        ['queued', 'running'].includes(prior.current.get(j.id) || '') &&
        ['failed', 'done'].includes(j.status),
    )
    prior.current = new Map(jobs.map((j) => [j.id, j.status]))
    if (!ended.length) return
    const failed = ended.filter((j) => j.status === 'failed').length
    const text =
      ended.length === 1
        ? ended[0].name + (failed ? ' 制作失败' : ' 已完成')
        : '任务完成 ' + (ended.length - failed) + ' 项，失败 ' + failed + ' 项'
    notify(text)
    if (
      document.hidden &&
      'Notification' in window &&
      Notification.permission === 'granted' &&
      localStorage.getItem('ga-notify') === 'on'
    ) {
      try {
        new Notification('GameArt Studio', { body: text })
      } catch {
        /* In-page notice remains available. */
      }
    }
  }, [jobs])
}

export function TaskActions({ ctx, jobs }: { ctx: Context; jobs: Job[] }) {
  const [busy, lock] = useState(false)
  const [enabled, set] = useState(() => {
    try {
      return localStorage.getItem('ga-notify') === 'on'
    } catch {
      return false
    }
  })
  const failed = jobs.filter((j) => j.status === 'failed')
  async function retry() {
    const pending = failed.slice(0, 100)
    const paidModels = pending.filter((j) => j.paid).map((j) => j.model)
    if (
      !confirm(
        '重试 ' +
          pending.length +
          ' 项失败任务，优先复用已保存的模型结果。' +
          (paidModels.length
            ? '最多重新发起 ' +
              paidModels.length +
              ' 次付费请求，可能重复扣费。确认使用 ' +
              paidModels.join('、') +
              '？'
            : '可能再次使用 Codex 额度。'),
      )
    )
      return
    lock(true)
    try {
      await request('retry-many', { ids: pending.map((j) => j.id), paidModels })
      await ctx.refresh()
      ctx.notify('已提交重试')
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      lock(false)
    }
  }
  async function notifications() {
    try {
      if (!enabled && (!('Notification' in window) || (await Notification.requestPermission()) !== 'granted'))
        throw Error()
      localStorage.setItem('ga-notify', enabled ? 'off' : 'on')
      set(!enabled)
    } catch {
      ctx.notify('浏览器未允许系统通知，仍会在页面内提示。')
    }
  }
  return (
    <div className="row wrap">
      <button className="btn" onClick={notifications}>
        {enabled ? '关闭桌面通知' : '开启桌面通知'}
      </button>
      {ctx.role !== 'viewer' && failed.length > 0 && (
        <button disabled={busy} className="btn" onClick={retry}>
          批量重试 · {Math.min(failed.length, 100)}
        </button>
      )}
    </div>
  )
}

export function Activity({ ctx, job }: { ctx: Context; job: Job }) {
  const [preview, view] = useState('')
  const events = job.timeline || []
  const live = job.status === 'running' || job.status === 'queued'
  const steps = ['等待', '准备', '制作', '打包', '入库']
  const at =
    job.status === 'done'
      ? 5
      : job.status === 'queued'
        ? 0
        : events.some((t) => t.label === '发布资源与入库')
          ? 4
          : events.some((t) => t.label === '保存资源包' || t.label.startsWith('整理帧'))
            ? 3
            : events.length > 1
              ? 2
              : 1
  return (
    <div className="task-progress">
      {live && (
        <div className="row wrap">
          <small>可离开此页，任务在后台继续</small>
          <button className="link" onClick={() => ctx.go('home')}>
            返回工作台
          </button>
        </div>
      )}
      <div className="phase-track" aria-label="任务步骤">
        {steps.map((label, i) => (
          <div key={label} className={i < at ? 'passed' : i === at ? (live ? 'current' : 'stopped') : ''}>
            {label}
          </div>
        ))}
      </div>
      {events.length > 0 && (
        <details open={live || job.status === 'failed'}>
          <summary>步骤记录 · {events.length}</summary>
          <ol>
            {events.map((step, i) => (
              <li key={i}>
                <time>{new Date(step.time).toLocaleTimeString()}</time>
                {step.label}
                {step.preview && (
                  <button
                    className="link"
                    onClick={() => view(api('jobs/' + job.id + '/step/' + step.preview))}
                  >
                    查看过程图
                  </button>
                )}
              </li>
            ))}
          </ol>
        </details>
      )}
      {preview && (
        <Dialog title="中间结果" close={() => view('')}>
          <img className="step-image" src={preview} alt="过程图" />
        </Dialog>
      )}
      {ctx.role !== 'viewer' && (
        <button className="link" onClick={() => reuse(ctx, job)}>
          复制参数
        </button>
      )}
    </div>
  )
}
