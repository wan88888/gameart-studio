import { useState } from 'react'
import { Star, ArrowUp, ArrowDown, X } from 'lucide-react'
import {
  blank,
  editRecipe,
  labels,
  styles,
  type Recipe,
  type Category,
  type Options,
  type Preset,
} from './catalog'
import { api, clock, download, file, kinds, request, type Context } from './core'

export function PresetFields({
  ctx,
  value,
  change,
  character,
  local,
  onPrompt,
}: {
  ctx: Context
  value: Options
  change: (o: Options) => void
  character: boolean
  local: boolean
  onPrompt: (s: string) => void
}) {
  const categories: Category[] = local
    ? ['flow']
    : character
      ? ['style', 'profile', 'prompt', 'flow']
      : ['style', 'prompt', 'flow']
  const history = [...new Set(ctx.jobs.map((j) => j.brief).filter(Boolean))]
  const chosen = categories.flatMap((k) => ctx.presets.filter((p) => p.id === value[k]))
  return (
    <details className="recipe-picker" open={chosen.length > 0 || undefined}>
      <summary>项目模板与工作流 {chosen.length > 0 && ' · ' + chosen.map((p) => p.name).join(' / ')}</summary>
      <div className="stack compact">
        {categories.map((k) => (
          <label key={k}>
            {labels[k]}
            <select value={value[k] || ''} onChange={(e) => change({ ...value, [k]: e.target.value })}>
              <option value="">不使用</option>
              {value[k] && !ctx.presets.some((p) => p.id === value[k]) && (
                <option disabled value={value[k]}>
                  模板已移除，请重新选择
                </option>
              )}
              {ctx.presets
                .filter((p) => p.kind === k)
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.star ? '★ ' : ''}
                    {p.name} · v{p.version}
                  </option>
                ))}
            </select>
          </label>
        ))}
        {chosen.map((p) => (
          <div key={p.id}>
            <small>
              {p.name} ·{' '}
              {p.kind === 'flow'
                ? [...p.steps.map((s) => steps[s]), outputs[p.output]].join(' → ')
                : [p.baseStyle, p.text, p.costume, p.size].filter(Boolean).join(' · ')}
            </small>
            <Swatches colors={p.palette} />
          </div>
        ))}
        {chosen.some((p) => p.reference) && (
          <small>
            固定原画优先于临时参考。生图会向所选模型发送参考图，图生视频只发送原画并沿用风格文字。
          </small>
        )}
        {!local && history.length > 0 && (
          <label>
            历史描述
            <select value="" onChange={(e) => onPrompt(e.target.value)}>
              <option value="">选择后填入描述</option>
              {history.map((t) => (
                <option key={t} value={t}>
                  {t.slice(0, 80)}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="row">
          <button type="button" className="link" onClick={() => ctx.go('templates')}>
            管理模板
          </button>
          <button type="button" className="link" onClick={() => ctx.go('flows')}>
            编辑工作流
          </button>
        </div>
      </div>
    </details>
  )
}
function Swatches({ colors }: { colors: string[] }) {
  return (
    <div className="row wrap">
      {colors.map((c, i) => (
        <span key={i} className="swatch" title={c} style={{ background: c }} />
      ))}
    </div>
  )
}
const steps: Record<string, string> = {
  slice: '网格切图',
  cutout: '自动抠图',
  trim: '裁去透明边',
  scale: '缩放',
  align: '底部对齐',
}
const outputs: Record<string, string> = { zip: '逐帧 PNG 包', engine: '游戏图集包', gif: '动态 GIF' }
function Flow({ form: f, set }: { form: Recipe; set: (v: Partial<Recipe>) => void }) {
  const move = (i: number, d: number) => {
    const list = [...f.steps]
    list.splice(i + d, 0, ...list.splice(i, 1))
    set({ steps: list })
  }
  return (
    <>
      <small>
        从生成结果或已有素材开始。点击添加处理步骤，切图固定在首位。生成时选用此流程，会在资源包中另存处理结果。
      </small>
      <div className="chips wrap">
        {Object.entries(steps).map(([k, v]) => (
          <button
            key={k}
            disabled={f.steps.includes(k)}
            onClick={() => set({ steps: k === 'slice' ? [k, ...f.steps] : [...f.steps, k] })}
          >
            ＋ {v}
          </button>
        ))}
      </div>
      {f.steps.map((s, i) => (
        <div className="recipe-row stack compact" key={s}>
          <div className="row between">
            <strong>
              {i + 1} · {steps[s]}
            </strong>
            <div className="row">
              <button title="上移" disabled={!i || f.steps[i - 1] === 'slice'} onClick={() => move(i, -1)}>
                <ArrowUp />
              </button>
              <button
                title="下移"
                disabled={s === 'slice' || i === f.steps.length - 1}
                onClick={() => move(i, 1)}
              >
                <ArrowDown />
              </button>
              <button title="移除步骤" onClick={() => set({ steps: f.steps.filter((x) => x !== s) })}>
                <X />
              </button>
            </div>
          </div>
          {s === 'slice' && (
            <div className="row">
              <label>
                列数
                <input
                  type="number"
                  min="1"
                  max="32"
                  value={f.cols}
                  onChange={(e) => set({ cols: +e.target.value })}
                />
              </label>
              <label>
                行数
                <input
                  type="number"
                  min="1"
                  max="32"
                  value={f.rows}
                  onChange={(e) => set({ rows: +e.target.value })}
                />
              </label>
            </div>
          )}
          {s === 'scale' && (
            <label>
              缩放比例 (%)
              <input
                type="number"
                min="10"
                max="400"
                value={f.scale}
                onChange={(e) => set({ scale: +e.target.value })}
              />
            </label>
          )}
          {s === 'cutout' && (
            <label>
              容差 · {f.tolerance}
              <input
                type="range"
                min="0"
                max="180"
                value={f.tolerance}
                onChange={(e) => set({ tolerance: +e.target.value })}
              />
            </label>
          )}
        </div>
      ))}
      <label>
        导出格式
        <select value={f.output} onChange={(e) => set({ output: e.target.value })}>
          {Object.entries(outputs).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
    </>
  )
}
export function Templates({ ctx, flow }: { ctx: Context; flow: boolean }) {
  const [f, edit] = useState(() => {
    const d = ctx.draft
    if (!flow && (d?.mode === 'profile' || d?.mode === 'prompt'))
      return { ...blank(d.mode), name: d.name || '', text: d.prompt || '', reference: d.reference || '' }
    return blank(flow ? 'flow' : 'style')
  })
  const [busy, lock] = useState(false)
  const [source, pick] = useState('')
  const [color, paint] = useState('#f48644')
  const set = (v: Partial<Recipe>) => edit({ ...f, ...v })
  const items = ctx.presets.filter((p) => p.kind === f.kind)
  const write = ctx.role !== 'viewer'
  async function run(fn: () => Promise<void>) {
    lock(true)
    try {
      await fn()
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      lock(false)
    }
  }
  function save() {
    run(async () => {
      await request('presets', f)
      await ctx.refresh()
      edit(blank(f.kind))
      ctx.notify('已保存到当前项目')
    })
  }
  function action(p: Preset, action: string) {
    if (action === 'delete' && !confirm('确定删除「' + p.name + '」？已提交的任务不受影响。')) return
    run(async () => {
      await request('presets/' + p.id, { action, version: p.version })
      if (action === 'delete' && f.id === p.id) edit(blank(f.kind))
      await ctx.refresh()
    })
  }
  function execute(p: Preset) {
    run(async () => {
      const resp = await fetch(api('run-flow'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset: source, flow: p.id }),
      })
      if (!resp.ok) throw Error((await resp.json()).error || '执行失败')
      const url = URL.createObjectURL(await resp.blob())
      download(url, p.name + (p.output === 'gif' ? '.gif' : '.zip'))
      setTimeout(() => URL.revokeObjectURL(url), 30000)
    })
  }
  function reference(key: 'reference' | 'side' | 'back', label: string) {
    const a = ctx.assets.find((a) => a.id === f[key])
    return (
      <label>
        {label}
        <div className="row">
          {a && <img className="mini-art" src={file(a, true)} alt="" />}
          <select value={f[key]} onChange={(e) => set({ [key]: e.target.value })}>
            <option value="">从项目素材选择</option>
            {ctx.assets
              .filter((a) => a.count === 1)
              .map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · v{a.version}
                </option>
              ))}
          </select>
        </div>
      </label>
    )
  }
  return (
    <>
      <div className="page-head row between">
        <h1>{flow ? '工作流编辑器' : '模板与档案'}</h1>
        {!flow && (
          <div className="chips">
            {(['style', 'profile', 'prompt'] as Category[]).map((k) => (
              <button className={k === f.kind ? 'selected' : ''} key={k} onClick={() => edit(blank(k))}>
                {labels[k]}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="split">
        <section className="panel stack">
          <div className="row between">
            <h2>
              {f.id ? '编辑' : '新建'}
              {labels[f.kind]}
            </h2>
            {f.id && (
              <button className="link" onClick={() => edit(blank(f.kind))}>
                取消编辑
              </button>
            )}
          </div>
          <label>
            名称
            <input
              maxLength={48}
              placeholder="输入项目内唯一名称"
              value={f.name}
              onChange={(e) => set({ name: e.target.value })}
            />
          </label>
          {flow ? (
            <Flow form={f} set={set} />
          ) : (
            <>
              <label>
                {f.kind === 'style' ? '画风说明' : f.kind === 'prompt' ? '提示词内容' : '角色特征'}
                <textarea
                  rows={4}
                  maxLength={f.kind === 'prompt' ? 1200 : 800}
                  placeholder={
                    f.kind === 'prompt' ? '用 {描述} 插入生成页的创意描述' : '描述轮廓、材质、笔触和视觉细节'
                  }
                  value={f.text}
                  onChange={(e) => set({ text: e.target.value })}
                />
              </label>
              {f.kind !== 'prompt' && (
                <>
                  {reference('reference', f.kind === 'profile' ? '固定原画 · 必选' : '风格参考 · 可选')}
                  {f.kind === 'profile' ? (
                    <>
                      {reference('side', '侧面原画')}
                      {reference('back', '背面原画')}
                      <label>
                        固定服装
                        <input
                          value={f.costume}
                          maxLength={300}
                          onChange={(e) => set({ costume: e.target.value })}
                        />
                      </label>
                      <small>
                        根据视角优先使用对应原画，缺省使用固定原画。服装和配色作为生成约束，仍需人工复核。
                      </small>
                    </>
                  ) : (
                    <>
                      <label>
                        基础画风
                        <select value={f.baseStyle} onChange={(e) => set({ baseStyle: e.target.value })}>
                          <option value="">沿用任务画风</option>
                          {styles.map((s) => (
                            <option key={s}>{s}</option>
                          ))}
                        </select>
                      </label>
                      <label>
                        默认尺寸
                        <select value={f.size} onChange={(e) => set({ size: e.target.value })}>
                          <option value="">沿用任务尺寸</option>
                          {['1024x1024', '1024x1536', '1536x1024'].map((s) => (
                            <option key={s}>{s}</option>
                          ))}
                        </select>
                      </label>
                    </>
                  )}
                  <div className="stack compact">
                    <h3>固定色板 · {f.palette.length}/12</h3>
                    <div className="row wrap">
                      {f.palette.map((c) => (
                        <button
                          key={c}
                          className="color-chip row"
                          onClick={() => set({ palette: f.palette.filter((x) => x !== c) })}
                        >
                          <span className="swatch" style={{ background: c }} />
                          {c} ×
                        </button>
                      ))}
                    </div>
                    <div className="row">
                      <input
                        aria-label="色板颜色"
                        type="color"
                        value={color}
                        onChange={(e) => paint(e.target.value)}
                      />
                      <code>{color}</code>
                      <button
                        className="btn"
                        disabled={f.palette.includes(color) || f.palette.length >= 12}
                        onClick={() => set({ palette: [...f.palette, color] })}
                      >
                        加入色板
                      </button>
                    </div>
                  </div>
                  <label>
                    避免出现
                    <input maxLength={300} value={f.avoid} onChange={(e) => set({ avoid: e.target.value })} />
                  </label>
                </>
              )}
            </>
          )}
          <button className="btn primary" disabled={!write || busy || !f.name.trim()} onClick={save}>
            保存{labels[f.kind]}
          </button>
        </section>
        <section className="stack">
          <div className="panel stack">
            <h2>
              项目{labels[f.kind]} · {items.length}
            </h2>
            {flow && (
              <label>
                试运行素材
                <select value={source} onChange={(e) => pick(e.target.value)}>
                  <option value="">选择已有版本</option>
                  {ctx.assets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · v{a.version}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!items.length && <p>保存后可在生成页选择{labels[f.kind]}，也可以在批量表格中填写名称。</p>}
            {items.map((p) => (
              <article className="recipe-row stack compact" key={p.id}>
                <div className="row between">
                  <strong>
                    {p.name} · v{p.version}
                  </strong>
                  <button
                    title={p.star ? '取消收藏' : '收藏'}
                    disabled={!write || busy}
                    onClick={() => action(p, 'star')}
                  >
                    <Star color={p.star ? '#ef9216' : 'currentColor'} fill={p.star ? '#ef9216' : 'none'} />
                  </button>
                </div>
                <small>
                  {flow
                    ? [...p.steps.map((s) => steps[s]), outputs[p.output]].join(' → ')
                    : p.text || p.costume}
                </small>
                <Swatches colors={p.palette} />
                <div className="row wrap">
                  <button
                    className="btn"
                    onClick={() =>
                      ctx.launch(p.kind === 'profile' ? 'character' : 'batch', {
                        templates: { [p.kind]: p.id },
                      })
                    }
                  >
                    用于生成
                  </button>
                  {flow && (
                    <button className="btn" disabled={busy || !source} onClick={() => execute(p)}>
                      执行并下载
                    </button>
                  )}
                  <button className="link" onClick={() => edit(editRecipe(p))}>
                    {write ? '编辑' : '查看'}
                  </button>
                  {write && (
                    <button className="link" disabled={busy} onClick={() => action(p, 'delete')}>
                      删除
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
          {f.kind === 'prompt' && (
            <div className="panel stack">
              <h2>描述历史</h2>
              {ctx.jobs
                .filter((j) => j.brief)
                .map((j) => (
                  <div key={j.id} className="recipe-row stack compact">
                    <small>
                      {clock(j.created)} · {kinds[j.kind]}
                    </small>
                    <p>{j.brief}</p>
                    <div className="row">
                      <button
                        className="link"
                        onClick={() =>
                          ctx.launch(j.kind, {
                            prompt: j.brief,
                            style: j.style,
                            view: j.view,
                            action: j.action,
                          })
                        }
                      >
                        复用描述
                      </button>
                      <button
                        className="link"
                        onClick={() => edit({ ...blank('prompt'), text: j.brief, name: j.name.slice(0, 48) })}
                      >
                        转为模板
                      </button>
                    </div>
                  </div>
                ))}
            </div>
          )}
        </section>
      </div>
    </>
  )
}
