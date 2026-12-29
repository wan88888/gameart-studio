import { useState, useEffect } from 'react'
import { clock, request, type Context } from './core'
type Status = {
  project: string
  enabled: boolean
  callback: boolean
  events: { eventId: string; event: string; time: number; status: string; attempts: number }[]
}
const path = 'integrations/playmix'
const states: Record<string, string> = {
  queued: '待发送',
  sending: '发送中',
  sent: '已发送',
  failed: '发送失败',
  recorded: '仅记录',
  revoked: '已撤销',
}
export function PlayMix({ ctx }: { ctx: Context }) {
  const [status, set] = useState<Status>(),
    [keys, show] = useState<{ token: string; signing: string }>(),
    [busy, lock] = useState(false)
  async function load() {
    try {
      set(await request<Status>(path))
    } catch (e) {
      ctx.notify((e as Error).message)
    }
  }
  useEffect(() => {
    if (ctx.role === 'admin') load()
  }, [ctx.role])
  async function toggle(enable: boolean) {
    if (status?.enabled && !confirm('当前凭据和待发送回调将立即失效。确定继续？')) return
    lock(true)
    try {
      const data = await request<{ token: string; signing: string }>(path, { enable })
      show(enable ? data : undefined)
      await load()
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <>
      <div className="page-head row between">
        <h1>PlayMix</h1>
        {status && (
          <button className="btn" onClick={load}>
            刷新记录
          </button>
        )}
      </div>
      {ctx.role !== 'admin' ? (
        <section className="panel">请联系管理员配置项目同步。</section>
      ) : (
        status && (
          <div className="split">
            <section className="panel stack">
              <h2>项目同步 · {status.enabled ? '已启用' : '未启用'}</h2>
              <p>
                专用凭据仅可读取当前项目每个素材最近一次确认采用的版本。撤销审核会更新清单，已下载的文件仍保留。
              </p>
              <div className="row wrap">
                <button className="btn primary" disabled={busy} onClick={() => toggle(true)}>
                  {status.enabled ? '轮换凭据' : '启用同步凭据'}
                </button>
                {status.enabled && (
                  <button className="btn" disabled={busy} onClick={() => toggle(false)}>
                    撤销凭据
                  </button>
                )}
              </div>
              {keys && (
                <div className="recipe-row stack compact">
                  <strong>仅显示一次，请妥善保存</strong>
                  <label>
                    PLAYMIX_TOKEN
                    <input readOnly value={keys.token} onClick={(e) => e.currentTarget.select()} />
                  </label>
                  <label>
                    回调签名密钥
                    <input readOnly value={keys.signing} onClick={(e) => e.currentTarget.select()} />
                  </label>
                  <button className="link" onClick={() => show(undefined)}>
                    已保存并隐藏
                  </button>
                </div>
              )}
              <h3>同步到游戏目录</h3>
              <p>
                在运行环境中设置 PLAYMIX_TOKEN。进入仓库执行以下命令，将输出路径替换为 PlayMix 工程资源目录。
              </p>
              <code className="mix-code">
                "$HOME/.codex/venvs/agent-sprite-forge/bin/forge-python" studio/sync_playmix.py --url{' '}
                {location.origin} --project {status.project} --output ./assets --interval 30
              </code>
              <small>
                每 30 秒校验一次，按差异下载 PNG 和八方向动画文件并更新 index.json。停止客户端即停止同步。
              </small>
            </section>
            <section className="panel stack">
              <h2>事件回调 · {status.callback ? '已配置' : '仅记录'}</h2>
              <small>
                在服务端设置 STUDIO_PLAYMIX_CALLBACK 并重启服务。接收端应校验时间和签名，按事件 ID 去重。
              </small>
              {status.events.length === 0 && <p>启用凭据后，将在这里记录任务结果和审核变更。</p>}
              {status.events.map((e) => (
                <div className="recipe-row stack compact" key={e.eventId}>
                  <strong>
                    {e.event} · {states[e.status]}
                  </strong>
                  <small>
                    {clock(e.time)} · 发送 {e.attempts} 次
                  </small>
                  <small>{e.eventId}</small>
                </div>
              ))}
            </section>
          </div>
        )
      )}
    </>
  )
}
