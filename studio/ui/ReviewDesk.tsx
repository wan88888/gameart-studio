import { Markup, reuse } from './FeedbackTools'
import type { Mark } from './catalog'
import { useState } from 'react'
import { clock, file, request, kinds, type Context, type Asset, type Job } from './core'
import { statusNames } from './catalog'
import { ProductionReview } from './Review'
export function AssetFeedback({ ctx, asset: a, job }: { ctx: Context; asset: Asset; job?: Job }) {
  const [note, type] = useState(''),
    [assignee, assign] = useState(''),
    [busy, lock] = useState(false),
    [error, warn] = useState('')
  const [mark, place] = useState<Mark>()
  const events = ctx.feedback[a.id] || [],
    state = events.at(-1)?.verdict || 'pending'
  const others = ctx.assets.filter((x) => x.family === a.family && x.id !== a.id)
  const [compare, pick] = useState('')
  const previous =
    others.find((x) => x.id === compare) || others.find((x) => x.version < a.version) || others[0]
  async function send(action: string) {
    lock(true)
    warn('')
    try {
      await request('feedback/' + a.id, { action, note, assignee, mark: note.trim() ? mark : undefined })
      await ctx.refresh()
      place(undefined)
      type('')
      assign('')
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  async function modify(operation: string) {
    lock(true)
    try {
      if (operation === 'restore-version') {
        const fresh = await request<{ id: string }>('assets/' + a.id + '/restore-version', {})
        await ctx.refresh()
        ctx.inspect({ ...a, id: fresh.id })
        ctx.notify('已将历史画面恢复为最新版本')
        return
      } else await request('library', { ids: [a.id], op: operation })
      await ctx.refresh()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const original =
    job ||
    ctx.jobs.find((j) => j.asset === a.origin && others.some((o) => o.id === a.origin)) ||
    ctx.jobs.find((j) => others.some((o) => o.id === j.asset && o.version < a.version))
  const oldJob = ctx.jobs.find((j) => j.asset === previous?.id)
  const panel = (
    <div className="stack compact">
      {previous && (
        <div className="stack compact">
          <h3>版本对比</h3>
          <div className="chips wrap">
            {others.map((x) => (
              <button
                key={x.id}
                className={x.id === previous.id ? 'selected' : ''}
                onClick={() => pick(x.id)}
              >
                v{x.version}
              </button>
            ))}
          </div>
          {previous && (
            <small>
              {[
                ['尺寸', previous.width + '×' + previous.height, a.width + '×' + a.height],
                ['帧数', previous.count, a.count],
                ['帧率', previous.fps, a.fps],
                ['模型', oldJob?.model, job?.model],
                ['风格', oldJob?.style, job?.style],
                ['视角', oldJob?.view, job?.view],
                ['描述', oldJob?.brief, job?.brief],
              ]
                .filter(([, x, y]) => x !== y)
                .map(([label, x, y]) => label + ' ' + (x || '无') + ' → ' + (y || '无'))
                .join(' · ') || '主要参数一致'}
            </small>
          )}
          <div className="review-compare">
            {[previous, a].map((x) => (
              <div key={x.id}>
                <img src={file(x)} alt={x.name} />
                <small>
                  v{x.version} · {statusNames[ctx.feedback[x.id]?.at(-1)?.verdict || 'pending']}
                </small>
              </div>
            ))}
          </div>
        </div>
      )}
      <Markup ctx={ctx} a={a} mark={mark} place={place} events={events} />
      {events.map((e, i) => (
        <div key={i} className="review-event">
          <strong>
            {e.actor} · {statusNames[e.action]}
            {e.action === 'submit' && e.assignee ? ' → ' + e.assignee : ''}
          </strong>
          <small>{clock(e.time)}</small>
          {e.note && <p>{e.note}</p>}
          {e.mark && (
            <button className="link" onClick={() => place(e.mark)}>
              定位第 {e.mark.frame} 帧
            </button>
          )}
          {e.mark && job?.tool === 'paint' && e.mark.frame <= 6 && ctx.role !== 'viewer' && (
            <button
              className="link"
              onClick={() =>
                ctx.launch('atelier', {
                  mode: 'refine',
                  name: a.name,
                  reference: job.id,
                  revisionOf: a.id,
                  feedback: e.note,
                  fields: { frame: e.mark!.frame, fix: e.note.slice(0, 300) },
                })
              }
            >
              修复此关键帧
            </button>
          )}
        </div>
      ))}
      {ctx.role !== 'viewer' && (
        <>
          <textarea
            value={note}
            maxLength={400}
            rows={2}
            placeholder="填写审核意见（可选）"
            onChange={(e) => type(e.target.value)}
          />
          {state !== 'accepted' && ctx.members.length > 0 && (
            <label>
              指定审核人（可选）
              <input
                list="members"
                value={assignee}
                onChange={(e) => assign(e.target.value)}
                placeholder="选择成员"
              />
              <datalist id="members">
                {ctx.members.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
          )}
          {error && <small className="error">{error}</small>}
          <div className="row wrap">
            {state !== 'accepted' && (
              <>
                <button className="btn" disabled={busy} onClick={() => send('submit')}>
                  提交审核
                </button>
                <button className="btn primary" disabled={busy} onClick={() => send('accepted')}>
                  确认采用
                </button>
                <button className="btn" disabled={busy} onClick={() => send('revise')}>
                  标记需修改
                </button>
              </>
            )}
            <button className="btn" disabled={busy || !note.trim()} onClick={() => send('comment')}>
              添加批注
            </button>
            {state !== 'pending' && (
              <button className="link" disabled={busy} onClick={() => send('pending')}>
                撤销审核
              </button>
            )}
            {state === 'accepted' && (
              <button
                className="btn"
                disabled={busy}
                onClick={() => modify(a.delivery ? 'remove' : 'delivery')}
              >
                {a.delivery ? '移出清单' : '加入交付清单'}
              </button>
            )}
            {others.some((v) => v.version > a.version) && (
              <button className="link" disabled={busy} onClick={() => modify('restore-version')}>
                恢复为新版本
              </button>
            )}
            {original && (
              <button className="link" onClick={() => reuse(ctx, original, a)}>
                {job ? '重新生成新版本' : '用原任务「' + original.name + '」参数返修'}
              </button>
            )}
          </div>
          <small>修改时请写明原因。审核通过后，此版本可供已启用的 PlayMix 同步。</small>
        </>
      )}
    </div>
  )
  return job?.packaged ? (
    <ProductionReview job={job}>{panel}</ProductionReview>
  ) : (
    <details className="review">
      <summary>协作审核 · {statusNames[state]}</summary>
      {panel}
    </details>
  )
}
export function ReviewDesk({ ctx }: { ctx: Context }) {
  const [tab, select] = useState(ctx.draft?.filter === 'submitted' ? 'submitted' : ''),
    [mine, filter] = useState(ctx.draft?.filter === 'mine')
  const entries = ctx.assets
    .map((a) => ({ a, last: ctx.feedback[a.id]?.at(-1) }))
    .filter(({ last }) => !mine || (last?.assignee === ctx.username && last?.verdict === 'submitted'))
    .sort((a, b) => (b.last?.time || b.a.created) - (a.last?.time || a.a.created))
  const list = entries.filter(({ last }) => !tab || tab === (last?.verdict || 'pending'))
  return (
    <>
      <div className="row between page-head">
        <h1>协作审核</h1>
        <label className="row">
          <input type="checkbox" checked={mine} onChange={(e) => filter(e.target.checked)} />
          待我审核
        </label>
      </div>
      <section className="panel stack">
        <div className="chips wrap">
          {['', 'pending', 'submitted', 'revise', 'accepted'].map((k) => (
            <button key={k} className={k === tab ? 'selected' : ''} onClick={() => select(k)}>
              {statusNames[k] || '全部'} ·{' '}
              {entries.filter((x) => !k || k === (x.last?.verdict || 'pending')).length}
            </button>
          ))}
        </div>
        {list.map(({ a, last }) => (
          <button className="desk-entry" key={a.id} onClick={() => ctx.inspect(a)}>
            <img className="mini-art" alt="" src={file(a, true)} />
            <div className="stack compact">
              <strong>
                {a.name} · v{a.version}
              </strong>
              <small>
                {kinds[a.kind]} · {clock(last?.time || a.created)}
                {last?.assignee ? ' · ' + last.assignee : ''}
                {last?.note ? ' · ' + last.note : ''}
              </small>
            </div>
            <span>{statusNames[last?.verdict || 'pending']}</span>
          </button>
        ))}
        {!list.length && <div className="empty">当前没有符合条件的版本</div>}
      </section>
    </>
  )
}
