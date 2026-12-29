import {
  AlertCircle,
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  ClipboardCheck,
  Clock3,
  FolderOpen,
  Grid3X3,
  Layers,
  Sparkles,
  WandSparkles,
  Workflow,
} from 'lucide-react'
import { Creators, Gallery, latest, pages, productionPages, tools, type Context, activeProject } from './core'
import { DraftList } from './Drafts'
import { workshopTitle } from './Atelier'
import { useState } from 'react'

export const historyKey = (user: string) => 'gameart-recent-' + JSON.stringify([activeProject, user])
type Recent = { page: string; tool: string }
function label(page: string, tool: string) {
  return workshopTitle(tool) || pages.find((p) => p.id === page)?.label || '未命名'
}
function recent(user: string): Recent[] {
  try {
    return JSON.parse(localStorage.getItem(historyKey(user)) || '[]')
  } catch {
    return []
  }
}
export function remember(user: string, page: string, tool = '') {
  if (['home', 'queue', 'library', 'models', 'review'].includes(page)) return
  try {
    const rest = recent(user).filter((x) => x.page !== page || x.tool !== tool)
    localStorage.setItem(historyKey(user), JSON.stringify([{ page, tool }, ...rest].slice(0, 4)))
  } catch {
    /* Recent tools are optional when storage is disabled. */
  }
}

export function Home({ ctx, create }: { ctx: Context; create: () => void }) {
  const [guide, toggle] = useState(false)
  const active = ctx.jobs.filter((j) => ['queued', 'running'].includes(j.status)).length
  const failed = ctx.jobs.filter((j) => j.status === 'failed').length
  const pending = ctx.assets.filter((a) => ctx.feedback[a.id]?.at(-1)?.verdict === 'submitted').length
  const mine = ctx.assets.filter((a) => {
    const e = ctx.feedback[a.id]?.at(-1)
    return e?.assignee === ctx.username && e.verdict === 'submitted'
  }).length
  const shortcuts = recent(ctx.userId)
  const favorites = ctx.presets.filter((p) => p.star && p.kind !== 'stage')
  return (
    <>
      <div className="desk-intro">
        <div className="hero">
          <h1>今天想制作什么？</h1>
          <p>从一张原画开始，制作可试玩的游戏素材</p>
          <div className="row">
            <button className="btn primary" onClick={create}>
              <WandSparkles />
              开始创作
            </button>
            <button className="btn" onClick={() => ctx.go('batch')}>
              <Layers />
              批量生成
            </button>
          </div>
        </div>
        <div className="desk-tasks">
          <h2>项目动态</h2>
          <button onClick={() => ctx.launch('queue', { filter: 'active' })}>
            <Clock3 />
            进行中<b>{active}</b>
            <ChevronRight />
          </button>
          <button onClick={() => ctx.launch('review', { filter: mine ? 'mine' : 'submitted' })}>
            <ClipboardCheck />
            {mine ? '待我审核' : '待审核'}
            <b>{mine || pending}</b>
            <ChevronRight />
          </button>
          <button
            className={failed ? 'needs-care' : ''}
            onClick={() => ctx.launch('queue', { filter: 'failed' })}
          >
            <AlertCircle />
            失败任务<b>{failed}</b>
            <ChevronRight />
          </button>
        </div>
      </div>
      <DraftList ctx={ctx} label={label} />
      <section>
        <div className="row between">
          <h2>
            <Sparkles />
            AI 创作
          </h2>
          <button className="link" aria-expanded={guide} onClick={() => toggle(!guide)}>
            <BookOpen />
            新手体验
          </button>
        </div>
        {guide && (
          <div className="guide row wrap">
            <div className="grow">
              <strong>试做一个八方向角色</strong>
              <p>选择本地模板，调好主色，点击「开始制作」。完成后即可操控角色，无需登录模型。</p>
            </div>
            <button
              className="btn"
              onClick={() => ctx.launch('atelier', { mode: 'directions', name: '我的第一个角色' })}
            >
              试用本地模板
            </button>
          </div>
        )}
        <Creators go={ctx.go} />
      </section>
      <section>
        <div className="row between">
          <h2>
            <Workflow />
            创作模板
          </h2>
          <button className="link" onClick={() => ctx.go('templates')}>
            管理与收藏
            <ChevronRight />
          </button>
        </div>
        <div className="starter-list">
          {favorites.map((p) => (
            <button
              key={p.id}
              onClick={() =>
                ctx.launch(p.kind === 'profile' ? 'character' : 'batch', { templates: { [p.kind]: p.id } })
              }
            >
              ★ {p.name}
            </button>
          ))}
          {[
            ['像素 RPG', '像素风', '森林探险队，墨绿斗篷的游侠、精灵宝箱与古树村落，复古像素，轮廓清晰'],
            ['休闲三消', 'Q 版卡通', '糖果王国，彩虹水果和圆润宝石，明亮配色，高辨识度的消除元素'],
            ['卡通塔防', '欧美卡通', '蒸汽机械塔防，黄铜炮台与蓝色能量核心，结构清晰，暖色高光'],
            ['模拟经营', '手绘水彩', '海滨花店，亚麻围裙店员、木架与盆栽，明亮柔和的春日配色'],
          ].map(([name, style, prompt]) => (
            <button key={name} onClick={() => ctx.launch('batch', { name, style, prompt })}>
              {name}
              <ArrowUpRight />
            </button>
          ))}
        </div>
      </section>
      <section>
        <div className="row between">
          <h2>
            <FolderOpen />
            最近素材
          </h2>
          <button className="link" onClick={() => ctx.go('library')}>
            查看全部
            <ChevronRight />
          </button>
        </div>
        <Gallery ctx={ctx} items={latest(ctx.assets).slice(0, 5)} />
      </section>
      <section>
        <h2>
          <Grid3X3 />
          常用工具
        </h2>
        {shortcuts.length > 0 && (
          <div className="row wrap recent-tools">
            <small>最近使用</small>
            {shortcuts.map(({ page, tool }) => (
              <button
                className="link"
                key={page + tool}
                onClick={() => (tool ? ctx.launch(page, { mode: tool }) : ctx.go(page))}
              >
                {label(page, tool)}
              </button>
            ))}
          </div>
        )}
        <div className="tools">
          {tools.map((t) => (
            <button key={t.id} onClick={() => ctx.go(t.id)}>
              <i style={{ background: t.color, color: t.ink }}>
                <t.icon />
              </i>
              <span>
                <strong>{t.label}</strong>
                <small>{t.desc}</small>
              </span>
              <ChevronRight />
            </button>
          ))}
        </div>
      </section>
      <section>
        <h2>
          <Workflow />
          团队生产
        </h2>
        <div className="production-shortcuts">
          {productionPages.map((p) => (
            <button key={p.id} onClick={() => ctx.go(p.id)}>
              <p.icon />
              {p.label}
            </button>
          ))}
        </div>
      </section>
    </>
  )
}
