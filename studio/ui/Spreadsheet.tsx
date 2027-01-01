import { useEffect, useState } from 'react'
import { FileSpreadsheet } from 'lucide-react'
import { api, dataURL, request, kinds, type Context } from './core'
import { omniModel, type Catalog } from './Production'
type Row = {
  name: string
  kind: string
  mode: string
  prompt: string
  link: string
  view: string
  styleId?: string
  flowId?: string
  promptId?: string
  profileId?: string
}
export function Spreadsheet({ ctx }: { ctx: Context }) {
  const [rows, set] = useState<Row[]>([]),
    [busy, lock] = useState(false),
    [error, warn] = useState(''),
    [name, label] = useState('')
  const [catalog, models] = useState<Catalog>(),
    [image, choose] = useState('codex-image_gen'),
    [video, motion] = useState('sprite')
  useEffect(() => {
    request<Catalog>('models')
      .then((c) => {
        models(c)
        choose(c.defaults.imageModel || 'codex-image_gen')
        motion(c.defaults.videoModel || 'sprite')
      })
      .catch((e) => warn(e.message))
  }, [])
  const calls = rows
    .filter((r) => r.mode !== 'fx')
    .map((r) => (r.kind === 'animation' && video !== 'sprite' ? video : image))
  const paidModels = calls.filter((id) => id !== 'codex-image_gen')
  const unavailable = calls.some((id) => !catalog?.models.find((m) => m.id === id)?.enabled)
  const summary = Array.from(new Set(calls))
    .map((id) => id + (id === omniModel ? '（每个动作 4 秒 · 720p）' : '') + ' × ' + calls.filter((c) => c === id).length)
    .join('，')
  async function read(file: File) {
    set([])
    warn('')
    label(file.name)
    lock(true)
    try {
      if (file.size > 2_000_000) throw Error('文件请控制在 2 MB 以内')
      set(await request<Row[]>('spreadsheet', { source: await dataURL(file) }))
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  async function submit() {
    if (
      paidModels.length &&
      !confirm(
        '本批次将发起 ' +
          paidModels.length +
          ' 次付费请求，可能产生费用。模型调用：' +
          summary +
          '。确认提交？',
      )
    )
      return
    lock(true)
    warn('')
    try {
      await request('generate', {
        items: rows.map((r) => ({
          ...r,
          imageModel: r.mode === 'fx' || (r.kind === 'animation' && video !== 'sprite') ? undefined : image,
          videoModel: r.kind === 'animation' ? video : undefined,
        })),
        batch: true,
        paidModels,
      })
      await ctx.refresh()
      ctx.go('queue')
      ctx.notify(rows.length + ' 个任务已加入队列')
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <>
      <div className="row between page-head">
        <h1>表格生成</h1>
        <a className="btn" href={api('batch-template')} download>
          下载 Excel 模板
        </a>
      </div>
      <section className="panel stack">
        <label className="sheet-load">
          <FileSpreadsheet />
          {name || '选择 Excel 或 CSV 文件'}
          <input
            hidden
            type="file"
            accept=".xlsx,.csv"
            disabled={busy || ctx.role === 'viewer'}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) read(f)
              e.target.value = ''
            }}
          />
          <small>读取首个工作表 · 展开动作后最多 100 项 · 2 MB</small>
        </label>
        <p>
          同表角色用名称关联，多个动作用顿号隔开。已建档的角色可以直接填角色档案名。模板按当前项目的名称匹配，导入后需确认提交。
        </p>
        {error && (
          <span role="alert" className="error">
            {error}
          </span>
        )}
        {!!rows.length && (
          <>
            <div className="split">
              {(['image', 'video'] as const).map((k) => (
                <label key={k}>
                  {k === 'image' ? '图片模型' : '动作生成方式'}
                  <select
                    value={k === 'image' ? image : video}
                    onChange={(e) => (k === 'image' ? choose : motion)(e.target.value)}
                  >
                    {k === 'video' && <option value="sprite">图片序列</option>}
                    {catalog?.models
                      .filter((m) => m.kind === k)
                      .map((m) => (
                        <option key={m.id} value={m.id} disabled={!m.enabled}>
                          {m.provider} · {m.label}
                          {m.notice && ' · ' + m.notice}
                          {m.id !== 'codex-image_gen' ? ' · 付费' : ''}
                        </option>
                      ))}
                  </select>
                </label>
              ))}
            </div>
            <div className="sheet-grid">
              <table>
                <thead>
                  <tr>
                    {['名称', '类型', '描述', '关联角色', '视角', '模板与档案'].map((s) => (
                      <th key={s}>{s}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => (
                    <tr key={i}>
                      <td>{r.name}</td>
                      <td>{r.mode === 'fx' ? '程序特效' : kinds[r.kind]}</td>
                      <td>{r.prompt}</td>
                      <td>{r.link}</td>
                      <td>{r.view}</td>
                      <td>
                        {[r.styleId, r.profileId, r.promptId, r.flowId]
                          .filter(Boolean)
                          .map((id) => ctx.presets.find((p) => p.id === id)?.name || '已删除')
                          .join(' / ')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="row between wrap">
              <div>
                <strong>{summary || '全部本地处理'}</strong>
                <small className={paidModels.length ? 'paid-note' : ''}>
                  付费请求 {paidModels.length} 次{unavailable ? ' · 请切换至可用模型' : ''}
                </small>
              </div>
              <button
                className="btn primary"
                disabled={busy || unavailable || ctx.role === 'viewer'}
                onClick={submit}
              >
                提交 {rows.length} 个任务
              </button>
            </div>
          </>
        )}
      </section>
    </>
  )
}
