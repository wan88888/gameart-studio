import { useState, useEffect } from 'react'
import { Heart, Plus, FolderOpen, SlidersHorizontal, PackageOpen } from 'lucide-react'
import {
  api,
  Dialog,
  download,
  Gallery,
  kinds,
  latest,
  request,
  type Context,
  type Asset,
  type Job,
} from './core'
import { statusNames } from './catalog'

const formats = [
  ['generic', '通用资源', 'PNG 图集、帧坐标 JSON 与清单'],
  ['preview', '策划预览', '原图及多帧素材的 GIF、静音 MP4'],
  ['art', '美术制作', '原尺寸透明 PNG 和逐帧 PNG 序列'],
  ['cocos', 'Cocos Creator', 'PNG、TexturePacker 格式 plist 与时序'],
  ['unity', 'Unity', '图集、切片参数和 Editor 导入脚本'],
  ['godot', 'Godot 4', 'SpriteFrames 资源和图集'],
  ['playmix', 'PlayMix', '已采用版本、校验清单和八方向文件'],
]
export function ExportPanel({ items }: { items: Asset[] }) {
  const [open, toggle] = useState(false),
    [preset, pick] = useState('generic'),
    [busy, lock] = useState(false),
    [error, warn] = useState('')
  async function pack() {
    lock(true)
    warn('')
    try {
      const response = await fetch(api('delivery'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: items.map((a) => a.id), preset }),
      })
      if (!response.ok) throw Error((await response.json()).error || '打包失败，请检查素材选择')
      const url = URL.createObjectURL(await response.blob())
      download(url, 'GameArt-' + preset + '.zip')
      setTimeout(() => URL.revokeObjectURL(url), 30000)
      toggle(false)
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <>
      <button
        className="btn"
        disabled={!items.length}
        onClick={() => {
          warn('')
          toggle(true)
        }}
      >
        <PackageOpen />
        导出资源
      </button>
      {open && (
        <Dialog title={'导出游戏资源 · ' + items.length + ' 项'} close={() => toggle(false)}>
          <div className="stack compact">
            {items.length > 100 && <small className="error">一次最多导出 100 项，请使用多选分批导出。</small>}
            <small>
              {items
                .slice(0, 3)
                .map((a) => a.name + ' v' + a.version)
                .join('、')}
              {items.length > 3 ? ' …' : ''}
            </small>
            {formats.map(([id, name, description]) => (
              <button
                className={'delivery-choice ' + (id === preset ? 'chosen' : '')}
                key={id}
                aria-pressed={preset === id}
                onClick={() => {
                  pick(id)
                  warn('')
                }}
              >
                <strong>{name}</strong>
                <small>{description}</small>
              </button>
            ))}
            {error && (
              <p role="alert" className="error">
                {error}
              </p>
            )}
            <button
              className="btn primary"
              disabled={busy || !items.length || items.length > 100}
              onClick={pack}
            >
              {busy ? '打包中…' : '下载 ZIP'}
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}

export function Library({
  ctx,
  query,
  importFile,
  detail,
}: {
  ctx: Context
  query: string
  importFile: () => void
  detail: string
}) {
  const [kind, type] = useState(''),
    [star, like] = useState(false),
    [release, deliver] = useState(false)
  const [filters, filter] = useState<Record<string, string>>({}),
    [advanced, expand] = useState(false)
  const [multi, mode] = useState(false),
    [selected, select] = useState<string[]>([])
  const [operation, op] = useState(''),
    [value, edit] = useState(''),
    [busy, lock] = useState(false),
    [error, warn] = useState('')
  const jobs = new Map(ctx.jobs.map((j) => [j.asset, j]))
  const all = release ? ctx.assets.filter((a) => a.delivery) : latest(ctx.assets)
  const fields: Record<string, (a: Asset, j?: Job) => string> = {
    文件夹: (a) => a.folder || '未归档',
    标签: (a) => a.tags,
    审核状态: (a) => statusNames[ctx.feedback[a.id]?.at(-1)?.verdict || 'pending'],
    作者: (a) => a.author || '历史或示例',
    美术风格: (_, j) => j?.style || '',
    模型: (a, j) => j?.model || a.source.split(':')[0],
    尺寸: (a) => a.width + ' × ' + a.height,
    批次: (_, j) => j?.batch?.slice(0, 8) || '',
  }
  const read = (a: Asset, key: string) => fields[key](a, jobs.get(a.id)) || ''
  const options = (key: string) =>
    [
      ...new Set(
        all.flatMap((a) => (key === '标签' ? read(a, key).split(',') : read(a, key))).filter(Boolean),
      ),
    ].sort()
  const items = all.filter(
    (a) =>
      (!kind || a.kind === kind) &&
      (!star || a.star) &&
      Object.entries(filters).every(
        ([k, v]) => !v || (k === '标签' ? read(a, k).split(',').includes(v) : read(a, k) === v),
      ) &&
      [a.name, kinds[a.kind], a.prompt, a.author, a.folder, a.tags]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )
  const picked = items.filter((a) => selected.includes(a.id))
  const canWrite = ctx.role !== 'viewer'
  function toggle(a: Asset) {
    if (selected.length >= 100 && !selected.includes(a.id)) return ctx.notify('一次最多选择 100 项')
    select(selected.includes(a.id) ? selected.filter((id) => id !== a.id) : [...selected, a.id])
  }
  async function act(action: string) {
    if (!picked.length) return
    if (action === 'trash' && !confirm('将选中素材及其所有版本移入回收站？')) return
    lock(true)
    warn('')
    try {
      await request('library', {
        ids: picked.map((a) => a.id),
        op: action,
        folder: action === 'move' ? value : '',
        tags: action === 'tags' ? value.split(/[,，]/) : [],
      })
      await ctx.refresh()
      select([])
      op('')
      edit('')
      ctx.notify('已更新 ' + picked.length + ' 项素材')
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.target instanceof HTMLElement && e.target.closest('input,textarea,select,[contenteditable]'))
        return
      if (!items.length || multi) return
      if (
        !detail &&
        e.code === 'Space' &&
        !document.querySelector('dialog') &&
        (e.target === document.body || (e.target as HTMLElement)?.closest?.('.cover'))
      ) {
        e.preventDefault()
        ctx.inspect(
          items.find((a) => a.id === (e.target as HTMLElement).closest('.asset')?.getAttribute('data-id')) ||
            items[0],
        )
      }
      if (
        detail &&
        ['ArrowLeft', 'ArrowRight'].includes(e.key) &&
        document.querySelectorAll('dialog').length === 1
      ) {
        e.preventDefault()
        const i = items.findIndex((a) => a.id === detail)
        ctx.inspect(items[(Math.max(0, i) + (e.key === 'ArrowLeft' ? -1 : 1) + items.length) % items.length])
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [detail, items, multi])
  const selectField = (key: string) => (
    <label key={key}>
      {key}
      <select
        aria-label={key}
        value={filters[key] || ''}
        onChange={(e) => filter({ ...filters, [key]: e.target.value })}
      >
        <option value="">全部</option>
        {options(key).map((o) => (
          <option key={o}>{o}</option>
        ))}
      </select>
    </label>
  )
  return (
    <>
      <div className="page-head">
        <h1>素材库</h1>
        <div className="row wrap">
          <button
            className={'btn ' + (release ? 'selected' : '')}
            onClick={() => {
              deliver(!release)
              filter({})
              select([])
              type('')
              like(false)
            }}
          >
            交付清单 · {ctx.assets.filter((a) => a.delivery).length}
          </button>
          <button className={'btn ' + (star ? 'selected' : '')} onClick={() => like(!star)}>
            <Heart />
            我的收藏
          </button>
          <button className="btn primary" disabled={!canWrite} onClick={importFile}>
            <Plus />
            导入素材
          </button>
        </div>
      </div>
      <div className="chips">
        {['', ...Object.keys(kinds)].map((k) => (
          <button key={k} className={kind === k ? 'selected' : ''} onClick={() => type(k)}>
            {kinds[k] || '全部'}
          </button>
        ))}
      </div>
      <div className="library-bar row wrap">
        {selectField('文件夹')}
        {selectField('标签')}
        <button
          className={'btn ' + (advanced ? 'selected' : '')}
          aria-expanded={advanced}
          onClick={() => expand(!advanced)}
        >
          <SlidersHorizontal />
          高级筛选
        </button>
        {Object.values(filters).some(Boolean) && (
          <button className="link" onClick={() => filter({})}>
            清除筛选
          </button>
        )}
        <div className="grow" />
        <small>{items.length} 项</small>
        <button
          className="btn"
          onClick={() => {
            mode(!multi)
            op('')
            select([])
            warn('')
          }}
        >
          {multi ? '退出多选' : '多选'}
        </button>
        {release && !multi && <ExportPanel items={items} />}
      </div>
      {advanced && <div className="advanced">{Object.keys(fields).slice(2).map(selectField)}</div>}
      {multi ? (
        <div className="bulk stack compact">
          <div className="row wrap">
            <button
              className="link"
              onClick={() =>
                select(
                  picked.length === Math.min(100, items.length) ? [] : items.slice(0, 100).map((a) => a.id),
                )
              }
            >
              {picked.length && picked.length === Math.min(100, items.length)
                ? '取消全选'
                : items.length > 100
                  ? '选前 100 项'
                  : '全选'}
            </button>
            <strong>已选 {picked.length} 项</strong>
            {canWrite &&
              [
                ['move', '移动'],
                ['tags', '设置标签'],
                ['star', '批量收藏'],
                ['unstar', '取消收藏'],
                [release ? 'remove' : 'delivery', release ? '移出清单' : '加入交付清单'],
                ['trash', '批量删除'],
              ].map(([id, name]) => (
                <button
                  key={id}
                  className="btn"
                  disabled={!picked.length || busy}
                  onClick={() => {
                    warn('')
                    edit('')
                    if (['move', 'tags'].includes(id)) op(id)
                    else void act(id)
                  }}
                >
                  {name}
                </button>
              ))}
            <ExportPanel items={picked} />
          </div>
          {operation && (
            <div className="row wrap">
              <input
                className="grow"
                list="folder-names"
                maxLength={operation === 'move' ? 60 : 480}
                aria-label={operation === 'move' ? '目标文件夹' : '新标签'}
                placeholder={
                  operation === 'move' ? '输入或选择文件夹，留空取消归档' : '覆盖原标签，多个标签用逗号分隔'
                }
                value={value}
                onChange={(e) => edit(e.target.value)}
              />
              <datalist id="folder-names">
                {options(operation === 'move' ? '文件夹' : '标签')
                  .filter((x) => x !== '未归档')
                  .map((x) => (
                    <option key={x}>{x}</option>
                  ))}
              </datalist>
              <button
                className="btn primary"
                onClick={() => act(operation)}
                disabled={busy || !picked.length}
              >
                应用到所有版本
              </button>
            </div>
          )}
          {error && <small className="error">{error}</small>}
        </div>
      ) : (
        <small className="library-help">空格快速预览 · 左右键切换 · 拖动素材到侧栏创作或工具入口</small>
      )}
      <section>
        <Gallery
          ctx={ctx}
          items={items}
          pick={multi ? toggle : undefined}
          selected={multi ? selected : undefined}
        />
      </section>
    </>
  )
}

export function AssetLinks({ ctx, a }: { ctx: Context; a: Asset }) {
  const related = new Set(
    [a.id, ...ctx.assets.filter((x) => x.family === a.family).map((x) => x.id)].filter(Boolean),
  )
  const jobs = new Set(ctx.jobs.filter((j) => j.asset && related.has(j.asset)).map((j) => j.id))
  const children = new Set(ctx.jobs.filter((j) => jobs.has(j.parent)).map((j) => j.asset))
  const links = ctx.assets.filter(
    (x) => x.family !== a.family && (related.has(x.origin) || x.id === a.origin || children.has(x.id)),
  )
  return (
    <>
      <small>
        <FolderOpen size={14} /> {a.folder || '未归档'} · {a.author || '历史或示例'}{' '}
        {a.tags && ' · ' + a.tags}
      </small>
      {links.length > 0 && (
        <div className="row wrap">
          <strong>关联素材</strong>
          {links.map((x) => (
            <button key={x.id} className="link" onClick={() => ctx.inspect(x)}>
              {x.name} v{x.version}
            </button>
          ))}
        </div>
      )}
    </>
  )
}
