import type { ProductionData } from './catalog'
import { useEffect, useState, type ReactNode } from 'react'
import { FolderPlus, LogOut, ShieldCheck } from 'lucide-react'
import { activeProject, Dialog, file, latest, request, type Asset, type Job } from './core'

type Role = 'admin' | 'editor' | 'viewer'
export type Actor = { id: string; name: string; role: Role; team: boolean }
export type Workspace = ProductionData & {
  assets: Asset[]
  trash: Asset[]
  jobs: Job[]
  projects: { id: string; name: string }[]
  queue: string
}
const roles = { admin: '管理员', editor: '创作者', viewer: '只读成员' }
export function Gate({ children }: { children: (actor: Actor) => ReactNode }) {
  const [user, setUser] = useState<Actor | null>()
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function identify() {
    try {
      setUser(await request<Actor>('me'))
      setError('')
    } catch (e) {
      setUser(null)
      if ((e as Error).message !== '登录已过期，请重新登录') setError('请检查工作台服务是否启动')
    }
  }
  useEffect(() => {
    void identify()
    const expired = () => {
      setUser(null)
      setPassword('')
    }
    window.addEventListener('studio-expired', expired)
    return () => window.removeEventListener('studio-expired', expired)
  }, [])
  if (user === undefined) return null
  if (user) return children(user)
  return (
    <div className="login-stage">
      <form
        className="panel stack"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          try {
            await request('login', { name, password })
            setPassword('')
            await identify()
          } catch (e) {
            setError((e as Error).message)
          } finally {
            setBusy(false)
          }
        }}
      >
        <img src="/fox.svg" alt="" width="48" />
        <h1>登录美术工作台</h1>
        <label>
          用户名
          <input required autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          密码
          <input
            required
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <small role="alert" className="error">
            {error}
          </small>
        )}
        <button disabled={busy} className="btn primary">
          登录
        </button>
      </form>
    </div>
  )
}

function switchTo(project: string) {
  sessionStorage.setItem('studio-project', project)
  location.hash = 'home'
  location.reload()
}
export function WorkspaceDialog({
  user,
  state,
  close,
  refresh,
  online,
}: {
  user: Actor
  state: Workspace
  close: () => void
  refresh: () => Promise<void>
  online: boolean
}) {
  const admin = user.team && user.role === 'admin'
  const [tab, choose] = useState('项目')
  const [error, report] = useState('')
  const [name, setName] = useState('')
  const [members, setMembers] = useState<Actor[]>([])
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<Role>('viewer')
  const [busy, wait] = useState(false)
  const trash = latest(state.trash)
  async function run(fn: () => Promise<void>) {
    report('')
    wait(true)
    try {
      await fn()
    } catch (e) {
      report((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function list() {
    setMembers(await request<Actor[]>('users'))
  }
  useEffect(() => {
    if (admin) void run(list)
  }, [admin])
  return (
    <Dialog title="工作区管理" close={close}>
      <div className="stack">
        <div className="row between">
          <strong>
            <ShieldCheck /> {user.name} · {roles[user.role]}
          </strong>
          {user.team && (
            <button
              className="link"
              onClick={() =>
                run(async () => {
                  await request('logout', {})
                  location.reload()
                })
              }
            >
              <LogOut />
              退出登录
            </button>
          )}
        </div>
        <div className="chips">
          {['项目', '回收站', ...(admin ? ['成员'] : [])].map((t) => (
            <button
              className={tab === t ? 'selected' : ''}
              key={t}
              onClick={() => {
                choose(t)
                setName('')
                report('')
              }}
            >
              {t}
            </button>
          ))}
        </div>
        {tab === '项目' && (
          <>
            <label>
              当前项目
              <select value={activeProject} onChange={(e) => switchTo(e.target.value)}>
                {state.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-3 gap-2">
              {[
                [latest(state.assets).length, '素材'],
                [
                  state.jobs.filter(
                    (j) => j.status === 'done' && !['video', 'fx', 'map', 'i2v'].includes(j.mode),
                  ).length,
                  '生图成功',
                ],
                [state.jobs.filter((j) => j.status === 'failed').length, '任务失败'],
              ].map(([n, t]) => (
                <div key={t} className="rounded-xl bg-orange-50 text-center py-3">
                  <strong className="text-orange-700">{n}</strong>
                  <small>{t}</small>
                </div>
              ))}
            </div>
            <small>
              按当前项目的任务统计，订阅余量以 ChatGPT 账户为准。
              {state.queue === 'Celery' ? 'Redis + Celery' : '本机队列'} · {online ? '实时连接' : '定时刷新'}
            </small>
            {user.role !== 'viewer' && (
              <form
                className="row"
                onSubmit={(e) => {
                  e.preventDefault()
                  void run(async () => switchTo((await request<{ id: string }>('projects', { name })).id))
                }}
              >
                <input
                  aria-label="新项目名称"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={48}
                  placeholder="新项目名称"
                />
                <button className="btn primary" disabled={!name.trim() || busy}>
                  <FolderPlus />
                  新建项目
                </button>
              </form>
            )}
            <small>切换项目会重新载入页面。项目分别保存素材与任务，团队成员按各自角色共享这些项目。</small>
            <a href="/docs" target="_blank" rel="noreferrer" className="link">
              开放 API 文档 ↗
            </a>
          </>
        )}
        {tab === '回收站' && (
          <>
            {!trash.length && <small>当前项目的回收站为空。</small>}
            {trash.map((a) => (
              <div key={a.family} className="row">
                <img src={file(a, true)} className="size-12 object-contain rounded-lg" alt="" />
                <div className="grow">
                  {a.name}
                  <small>共 {a.version} 个版本</small>
                </div>
                {user.role !== 'viewer' && (
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await request('restore', { family: a.family })
                        await refresh()
                      })
                    }
                  >
                    恢复
                  </button>
                )}
              </div>
            ))}
          </>
        )}
        {tab === '成员' && (
          <>
            {members.map((m) => (
              <div className="row between" key={m.id}>
                <strong>{m.name}</strong>
                <select
                  aria-label={m.name + '的权限'}
                  disabled={busy || m.id === user.id}
                  value={m.role}
                  onChange={(e) =>
                    run(async () => {
                      await request('users/' + m.id, { role: e.target.value })
                      await list()
                    })
                  }
                >
                  {Object.entries(roles).map(([v, t]) => (
                    <option key={v} value={v}>
                      {t}
                    </option>
                  ))}
                </select>
              </div>
            ))}
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault()
                void run(async () => {
                  await request('users', { name, password, role })
                  setPassword('')
                  setName('')
                  await list()
                })
              }}
            >
              <input
                placeholder="新成员用户名"
                required
                maxLength={40}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <input
                type="password"
                autoComplete="new-password"
                placeholder="初始密码，至少 12 位"
                required
                minLength={12}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <select aria-label="新成员权限" value={role} onChange={(e) => setRole(e.target.value as Role)}>
                {Object.entries(roles).map(([v, t]) => (
                  <option key={v} value={v}>
                    {t}
                  </option>
                ))}
              </select>
              <button className="btn primary" disabled={busy}>
                添加成员
              </button>
            </form>
          </>
        )}
        {error && (
          <small className="error" role="alert">
            {error}
          </small>
        )}
      </div>
    </Dialog>
  )
}
