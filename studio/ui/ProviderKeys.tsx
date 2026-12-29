import { useState } from 'react'
import { KeyRound, Trash2 } from 'lucide-react'
import { request, type Context } from './core'
import type { Catalog } from './Production'

export function ProviderKeys({
  catalog,
  ctx,
  refresh,
}: {
  catalog: Catalog
  ctx: Context
  refresh: () => Promise<void>
}) {
  const [id, choose] = useState('xai')
  const provider = catalog.providers.find((p) => p.id === id) || catalog.providers[0]
  return (
    <section className="stack provider-panel">
      <h2>
        <KeyRound /> 付费 API
      </h2>
      <small>配置密钥只解锁该服务的模型。任务提交前会再次确认，失败不会切换服务。</small>
      <label>
        服务商
        <select value={provider.id} onChange={(e) => choose(e.target.value)}>
          {catalog.providers.map((p) => (
            <option value={p.id} key={p.id}>
              {p.name} · {p.kinds.includes('video') ? '图片和视频' : '图片'}
              {p.configured ? ' · 已配置' : ''}
            </option>
          ))}
        </select>
      </label>
      {provider.directUpload && <small>xAI 视频已启用服务端 S3 直传，生成前请确认存储桶和供应商权限。</small>}
      <KeyForm
        key={provider.id + provider.remaining + provider.configured}
        provider={provider}
        ctx={ctx}
        refresh={refresh}
      />
    </section>
  )
}

function KeyForm({
  provider,
  ctx,
  refresh,
}: {
  provider: Catalog['providers'][number]
  ctx: Context
  refresh: () => Promise<void>
}) {
  const [key, setKey] = useState('')
  const [remaining, limit] = useState(provider.configured ? provider.remaining : 10)
  const [editors, allow] = useState(provider.editors)
  const [busy, setBusy] = useState(false)
  const [error, report] = useState('')
  async function save(remove = false) {
    if (remove && !confirm('移除 ' + provider.name + ' 密钥？关联的排队任务将无法发出新请求。')) return
    setBusy(true)
    report('')
    try {
      await request('providers/' + provider.id, remove ? { remove } : { key, remaining, editors })
      setKey('')
      await refresh()
      ctx.notify(remove ? '已移除密钥' : '配置已保存，未发送付费请求')
    } catch (e) {
      report((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <label>
        API Key
        <input
          type="password"
          value={key}
          autoComplete="new-password"
          spellCheck={false}
          onChange={(e) => setKey(e.target.value)}
          placeholder={
            provider.configured ? '已加密保存，留空保留原密钥' : '在此输入密钥，仅发送至工作台后端'
          }
        />
      </label>
      <label>
        剩余可调用次数
        <input
          type="number"
          min={0}
          max={100000}
          value={remaining}
          onChange={(e) => limit(+e.target.value)}
        />
      </label>
      <small>所有项目共用。每次尝试扣 1 次，失败也计入。设为 0 即暂停。实际费用以供应商账单为准。</small>
      <label className="row">
        <input type="checkbox" checked={editors} onChange={(e) => allow(e.target.checked)} />
        允许团队创作者使用该付费服务
      </label>
      {error && (
        <small role="alert" className="error">
          {error}
        </small>
      )}
      <div className="row wrap">
        <button
          className="btn"
          disabled={
            busy ||
            (!key.trim() && !provider.configured) ||
            !Number.isInteger(remaining) ||
            remaining < 0 ||
            remaining > 100000
          }
          onClick={() => save()}
        >
          保存 API 配置
        </button>
        {provider.configured && (
          <button className="btn" disabled={busy} onClick={() => save(true)}>
            <Trash2 />
            移除密钥
          </button>
        )}
      </div>
      {provider.configured && <small>更新配置后，尚未发出的旧任务需重新确认。</small>}
    </>
  )
}
