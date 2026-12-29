import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type Dispatch,
  type SetStateAction,
} from 'react'
import { Copy, FilePlus2, Trash2 } from 'lucide-react'
import type { Draft } from './catalog'
import { activeProject, clock, type Context } from './core'

type Fields = Record<string, unknown>
type Entry = {
  scope: string
  id: string
  page: string
  tool: string
  title: string
  updated: number
  submitted?: string[]
}
type Document = { entry: Entry; values: Fields; seed?: Draft; input?: string }
const scopeOf = (ctx: Context) => JSON.stringify([activeProject, ctx.userId])
const newId = () => crypto.getRandomValues(new Uint32Array(4)).join('-')
let connection: Promise<IDBDatabase> | undefined

function database() {
  return (connection ??= new Promise<IDBDatabase>((resolve, reject) => {
    const req = indexedDB.open('gameart-creation', 1)
    req.onupgradeneeded = () => {
      req.result.createObjectStore('entries', { keyPath: ['scope', 'id'] }).createIndex('scope', 'scope')
      req.result.createObjectStore('fields')
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  }))
}
function read<T>(req: IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}
async function entries(scope: string): Promise<Entry[]> {
  const db = await database()
  const rows = await read<Entry[]>(
    db.transaction('entries').objectStore('entries').index('scope').getAll(scope),
  )
  return rows.sort((a, b) => b.updated - a.updated)
}
function range({ scope, id }: Entry) {
  return IDBKeyRange.bound([scope, id, ''], [scope, id, '\uffff'])
}
async function load(entry: Entry): Promise<Document> {
  const db = await database()
  const fields = db.transaction('fields').objectStore('fields')
  const rows: [string, unknown][] = await read(fields.getAll(range(entry)))
  const { seed, input, ...values } = Object.fromEntries(rows)
  return { entry, values, seed: seed as Draft, input: input as string }
}
// Write the index and changed fields atomically. Typing never rewrites an unchanged upload.
async function persist(entry: Entry, changes?: Fields, replace?: Entry) {
  const db = await database()
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(['entries', 'fields'], 'readwrite')
    const index = tx.objectStore('entries'),
      data = tx.objectStore('fields')
    tx.oncomplete = () => resolve()
    tx.onabort = () => reject(tx.error)
    if (replace) {
      index.delete([replace.scope, replace.id])
      data.delete(range(replace))
    }
    const key = [entry.scope, entry.id]
    if (!changes) {
      index.delete(key)
      data.delete(range(entry))
    } else {
      index.put(entry)
      for (const [k, v] of Object.entries(changes)) data.put([k, v], [...key, k])
    }
  })
}
export type Form = {
  field: <T>(name: string, initial: T) => [T, Dispatch<SetStateAction<T>>]
  has: (name: string) => boolean
  finish: (ids?: string[], defaults?: Fields) => Promise<void>
  requestId: string
  controls: ReactNode
  pro: boolean
}
const storageError = '浏览器无法保存草稿，请检查可用空间或网站存储权限。离开前请备份输入。'
type EditorProps = {
  ctx: Context
  page: string
  tool?: string
  children: (ctx: Context, form: Form) => ReactNode
}

export function Editor(props: EditorProps) {
  const { ctx, page, tool = '' } = props
  const [doc, setDoc] = useState<Document>()
  const [warning, warn] = useState('')
  const [version, reset] = useState(0)
  const scope = scopeOf(ctx)
  useEffect(() => {
    let live = true
    const seed = ctx.draft
    const fresh = !!ctx.input || (seed && Object.keys(seed).some((k) => k !== 'mode'))
    const empty: Document = {
      entry: { id: newId(), scope, page, tool, title: '', updated: 0 },
      values: {},
      seed,
      input: ctx.input?.id,
    }
    async function open() {
      if (fresh && !seed?.resume) return empty
      const id = seed?.resume || history.state?.creation
      const options = (await entries(scope)).filter(
        (e) => e.page === page && e.tool === tool && (!e.submitted || e.id === id),
      )
      const entry = options.find((e) => e.id === id) || (seed?.resume ? undefined : options[0])
      if (!entry) return empty
      const doc = await load(entry)
      if (entry.submitted) {
        doc.entry = { ...entry, submitted: undefined }
        await persist(doc.entry, {})
      }
      return doc
    }
    open()
      .then((d) => {
        if (live) setDoc(d)
      })
      .catch(() => {
        if (live) {
          setDoc(empty)
          warn(storageError)
        }
      })
    return () => {
      live = false
    }
  }, [scope, page, tool])
  if (!doc) return <small>正在打开创作区…</small>
  return (
    <FieldsEditor
      {...props}
      key={version}
      doc={doc}
      warning={warning}
      fresh={() => {
        history.replaceState(null, '')
        setDoc({ entry: { ...doc.entry, id: newId(), updated: 0, title: '' }, values: {} })
        reset((v) => v + 1)
      }}
    />
  )
}

function FieldsEditor({
  ctx,
  doc,
  warning,
  fresh,
  children,
  page,
  tool,
}: EditorProps & { doc: Document; warning: string; fresh: () => void }) {
  const intent = useRef(doc.entry.id)
  const [values, update] = useState(() => (doc.entry.updated ? doc.values : doc.seed?.fields || doc.values))
  const [message, show] = useState(warning || (doc.entry.updated ? '已恢复本机草稿' : ''))
  const last = useRef<Fields>(doc.values)
  const revision = useRef(0)
  const stored = useRef(!!doc.entry.updated)
  const modeKey = 'gameart-pro-' + doc.entry.scope
  const [pro, setPro] = useState(() => {
    try {
      return localStorage.getItem(modeKey) === '1'
    } catch {
      return false
    }
  })
  function field<T>(key: string, initial: T): [T, Dispatch<SetStateAction<T>>] {
    return [
      key in values ? (values[key] as T) : initial,
      (next) =>
        update((prev) => ({
          ...prev,
          [key]:
            typeof next === 'function'
              ? (next as (old: T) => T)(key in prev ? (prev[key] as T) : initial)
              : next,
        })),
    ]
  }
  const seed = doc.seed && { ...doc.seed, fields: undefined }
  const title = String(values.name || seed?.name || values.prompt || seed?.prompt || '')
    .trim()
    .slice(0, 36)
  useLayoutEffect(() => {
    if (
      history.state?.creation !== doc.entry.id &&
      (doc.entry.updated || values !== last.current || seed?.resume)
    )
      history.replaceState({ creation: doc.entry.id }, '')
    if (
      values === last.current &&
      (stored.current || (!doc.input && (!seed || Object.keys(seed).every((k) => k === 'mode'))))
    )
      return
    const changes: Fields = {}
    if (!stored.current) Object.assign(changes, { seed, input: doc.input })
    for (const k in values) if (!stored.current || last.current[k] !== values[k]) changes[k] = values[k]
    last.current = values
    stored.current = true
    const ticket = ++revision.current
    show('保存中…')
    persist({ ...doc.entry, title, updated: Date.now() }, changes)
      .then(() => {
        if (ticket === revision.current) show('已保存到本机')
      })
      .catch(() => {
        stored.current = false
        if (ticket === revision.current) show(storageError)
      })
  }, [values])
  async function finish(ids: string[] = [], defaults: Fields = {}) {
    intent.current = newId()
    revision.current++
    stored.current = false
    try {
      if (ids.length) {
        const submitted = { ...doc.entry, id: newId(), submitted: ids, title, updated: Date.now() }
        await persist(submitted, { seed, input: doc.input, ...defaults, ...values }, doc.entry)
      } else await persist(doc.entry)
      show('')
    } catch {
      ctx.notify('无法更新本机草稿，请检查网站存储空间。')
    }
  }
  const prompt = String(values.prompt ?? seed?.prompt ?? '')
  const controls = (
    <div className="draft-bar row wrap">
      {!['preview', 'process', 'sheet'].includes(page) &&
        !['world', 'styles', 'side', 'edit'].includes(tool || '') && (
          <div className="mode-tabs" role="group" aria-label="创作模式">
            {['简单模式', '专业模式'].map((title, i) => (
              <button
                key={title}
                aria-pressed={pro === !!i}
                onClick={() => {
                  setPro(!!i)
                  try {
                    localStorage.setItem(modeKey, String(i))
                  } catch {
                    ctx.notify('浏览器无法记住模式偏好')
                  }
                }}
              >
                {title}
              </button>
            ))}
          </div>
        )}
      <small className={message.includes('无法') ? 'error' : ''} aria-live="polite">
        {message}
      </small>
      <div className="row wrap draft-actions">
        {prompt.trim() && ctx.role !== 'viewer' && (
          <button
            className="link"
            onClick={() => ctx.launch('templates', { mode: 'prompt', name: title, prompt })}
          >
            另存为提示词模板
          </button>
        )}
        <button className="link" onClick={fresh}>
          <FilePlus2 />
          新建草稿
        </button>
      </div>
    </div>
  )
  return children(
    { ...ctx, draft: seed, input: ctx.assets.find((a) => a.id === doc.input) },
    { requestId: intent.current, field, has: (k) => k in values, finish, controls, pro },
  )
}

// Submitted inputs remain private to this browser until the queue reports an outcome.
export function useDrafts(ctx: Context) {
  const [rows, set] = useState<Entry[]>([])
  const [version, refresh] = useState(0)
  const scope = scopeOf(ctx)
  useEffect(() => {
    let live = true
    const status = new Map(ctx.jobs.map((j) => [j.id, j.status]))
    entries(scope)
      .then(async (entries) => {
        if (!live) return
        const visible: Entry[] = []
        for (const row of entries) {
          if (!row.submitted) visible.push(row)
          else {
            const states = row.submitted.map((id) => status.get(id))
            if (states.includes('failed')) visible.push(row)
            else if (
              states.every((s) => s === 'done' || s === 'cancelled') ||
              Date.now() - row.updated > 7 * 86400000
            )
              await persist(row)
          }
        }
        if (live) set(visible)
      })
      .catch(() => {
        if (live) ctx.notify(storageError)
      })
    return () => {
      live = false
    }
  }, [scope, version, ctx.jobs])
  const resume = (row: Entry) => {
    if (
      row.submitted &&
      row.submitted.length > 1 &&
      !window.confirm('将打开原批次的全部设置。请检查选中项，避免再次生成已完成的素材。')
    )
      return
    ctx.launch(row.page, { mode: row.tool, resume: row.id })
  }
  return { rows, resume, reload: () => refresh((v) => v + 1) }
}

export function DraftList({ ctx, label }: { ctx: Context; label: (page: string, tool: string) => string }) {
  const { rows, resume, reload } = useDrafts(ctx)
  const [all, expand] = useState(false)
  async function manage(row: Entry, copy: boolean) {
    try {
      if (copy) {
        const { values, seed, input } = await load(row)
        await persist(
          {
            ...row,
            submitted: undefined,
            id: newId(),
            updated: Date.now(),
            title: (row.title || label(row.page, row.tool)) + ' 副本',
          },
          { ...values, seed, input, name: (row.title || label(row.page, row.tool)).slice(0, 32) + ' 副本' },
        )
      } else {
        if (!confirm('删除这份本机草稿及其上传文件？已生成的素材会保留。')) return
        await persist(row)
      }
      reload()
    } catch {
      ctx.notify(storageError)
    }
  }
  if (!rows.length) return null
  return (
    <section>
      <div className="row between">
        <h2>继续创作</h2>
        <small>仅当前浏览器 · {rows.length} 份草稿</small>
        {rows.length > 3 && (
          <button className="link" onClick={() => expand(!all)}>
            {all ? '收起' : '查看全部草稿'}
          </button>
        )}
      </div>
      <div className="draft-list">
        {rows.slice(0, all ? rows.length : 3).map((row) => (
          <div key={row.id} className="row">
            <button className="draft-name" onClick={() => resume(row)}>
              <strong>{row.title || label(row.page, row.tool)}</strong>
              <small>
                {row.submitted ? '失败 · ' : ''}
                {label(row.page, row.tool)} · {clock(row.updated)}
              </small>
            </button>
            <button className="icon" aria-label="复制草稿" onClick={() => manage(row, true)}>
              <Copy />
            </button>
            <button className="icon" aria-label="删除草稿" onClick={() => manage(row, false)}>
              <Trash2 />
            </button>
          </div>
        ))}
      </div>
    </section>
  )
}
