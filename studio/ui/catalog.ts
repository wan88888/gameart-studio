export const styles = [
  '像素风',
  '欧美卡通',
  '日系动漫',
  'Q 版卡通',
  '手绘水彩',
  '低多边形',
  '3D 卡通',
  '写实奇幻',
  '跟随参考图',
]
export const labels = {
  style: '风格模板',
  profile: '角色档案',
  prompt: '提示词',
  flow: '工作流',
  stage: '组合预览',
}
export type Category = keyof typeof labels
export type Layer = {
  asset: string
  x: number
  y: number
  scale: number
  flip: boolean
  fps: number
  opacity: number
}
export type Recipe = {
  id: string
  version: number
  name: string
  kind: Category
  reference: string
  side: string
  back: string
  costume: string
  text: string
  avoid: string
  palette: string[]
  baseStyle: string
  size: string
  steps: string[]
  cols: number
  rows: number
  tolerance: number
  scale: number
  output: string
  layers: Layer[]
}
export type Preset = Recipe & { star: number; updated: number }
export type Mark = { frame: number; x: number; y: number }
export type Feedback = {
  mark?: Mark
  action: string
  actor: string
  assignee: string
  time: number
  note: string
  verdict: string
}
export type Options = Partial<Record<Category, string>>
export type Draft = {
  fields?: Record<string, unknown>
  replay?: string
  snapshots?: Preset[]
  resume?: string
  image?: string
  fps?: number
  rows?: number
  cols?: number
  filter?: string
  from?: string
  templates?: Options
  prompt?: string
  name?: string
  view?: string
  style?: string
  size?: string
  action?: string
  revisionOf?: string
  mode?: string
  reference?: string
  cells?: string
  feedback?: string
}
export type ProductionData = { presets: Preset[]; feedback: Record<string, Feedback[]>; members: string[] }
export const blank = (kind: Category): Recipe => ({
  kind,
  name: '',
  version: 0,
  id: '',
  text: '',
  avoid: '',
  reference: '',
  side: '',
  back: '',
  costume: '',
  palette: [],
  baseStyle: '',
  size: '',
  steps: [],
  cols: 3,
  rows: 2,
  scale: 100,
  tolerance: 32,
  output: 'zip',
  layers: [],
})
export function editRecipe(p: Preset): Recipe {
  const { star, updated, ...item } = p
  return item
}
export const statusNames: Record<string, string> = {
  pending: '待确认',
  submitted: '审核中',
  accepted: '已确认',
  revise: '需修改',
  comment: '批注',
  submit: '提交审核',
  legacy: '历史审核',
}
