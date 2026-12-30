import { styles, type Draft } from './catalog'
import { modules, type Asset, type Context, type Job } from './core'

export function NextSteps({ ctx, a, job }: { ctx: Context; a: Asset; job?: Job }) {
  const base: Draft = {
    name: a.name,
    reference: a.id,
    fps: a.fps,
    style: styles.includes(job?.style || '') ? job?.style : '跟随参考图',
  }
  const items: [string, () => void][] = []
  const add = (label: string, page: string, seed: Draft) => items.push([label, () => ctx.launch(page, seed)])
  const workshop = (label: string, mode: string) =>
    add(label, 'atelier', { mode, name: a.name, image: a.id, fps: a.fps, rows: a.rows, cols: a.cols })
  if (a.count > 1) items.push(['预览动画', () => ctx.go('preview', a)])
  else add('生成动画', 'animation', base)
  if (job?.tool === 'paint')
    add('补帧与修复', 'atelier', { mode: 'refine', reference: job.id, name: a.name, fps: a.fps })
  if (job?.tool === 'directions')
    add('放入地图试玩', 'atelier', { mode: 'world', reference: job.id, name: a.name })
  if (a.count === 1 && ['character', 'image'].includes(a.kind)) {
    workshop('八方向角色', 'directions')
    workshop('精绘动作', 'paint')
    workshop('动态待机', 'idle')
    add('换装', 'character', { ...base, prompt: '保留人物五官、发型和比例，更换服装为' })
    add('创建角色档案', 'templates', { ...base, mode: 'profile' })
  }
  if (a.kind === 'scene') {
    workshop('地图试玩', 'world')
    workshop('场景风格探索', 'styles')
  }
  if (a.kind === 'item' && a.count === 1) workshop('旋转道具', 'turn')
  if (a.kind === 'effect' && a.count > 1) workshop('特效图集处理', 'effects')
  if (['item', 'ui', 'scene', 'effect'].includes(a.kind))
    add('生成同系列', a.kind, {
      ...base,
      prompt: job?.brief || a.prompt,
      view: job && modules.find((m) => m.id === a.kind)?.views.includes(job.view) ? job.view : undefined,
      size: job?.size,
      templates:
        job?.templates.style && ctx.presets.some((p) => p.id === job.templates.style)
          ? { style: job.templates.style }
          : undefined,
      mode: a.kind === 'effect' ? 'ai' : undefined,
    })

  return (
    <div className="next-steps">
      <strong>继续制作</strong>
      <div className="row wrap">
        {items.map(([label, run], i) => (
          <button className={i === 0 ? 'btn primary' : 'btn'} key={label} onClick={run}>
            {label}
          </button>
        ))}
      </div>
    </div>
  )
}
