import { Board, Bundle, Fps, actions, defaultGrid, effects, effectNames, type Catalog } from './Production'
import { useEffect, useState } from 'react'
import {
  Check,
  ChevronRight,
  CircleAlert,
  ClipboardList,
  Image,
  Layers,
  LoaderCircle,
  Sparkles,
  WandSparkles,
} from 'lucide-react'
import {
  type Context,
  type Asset,
  Gallery,
  latest,
  Picker,
  Upload,
  dataURL,
  source,
  modules,
  request,
  kinds,
  clock,
  file,
} from './core'

export function Generate({ ctx, page }: { ctx: Context; page: string }) {
  const batch = page === 'batch',
    animation = page === 'animation'
  const m = modules.find((x) => x.id === page) || modules[0]
  const [style, setStyle] = useState(animation ? '跟随参考图' : '像素风')

  const editMap = page === 'scene' && ctx.input?.kind === 'scene'
  const oldMap = editMap ? ctx.jobs.find((j) => j.asset === ctx.input?.id) : undefined
  const [view, setView] = useState(editMap ? '俯视地图' : m.views[0])
  const [sceneView, setSceneView] = useState('俯视地图')
  const [fxView, setFxView] = useState('爆炸特效')
  const [sceneMode, setSceneMode] = useState(editMap ? 'map' : 'ai')
  const [motionMode, setMotionMode] = useState('ai')
  const [fxMode, setFxMode] = useState('sequence')
  const [fps, setFps] = useState(10)
  const [color, setColor] = useState('#fe7b38')
  const [intensity, setIntensity] = useState(16)
  const [catalog, setCatalog] = useState<Catalog>()
  const [cycle, setCycle] = useState(false)
  const [keyMode, setKey] = useState('auto')
  const [video, setVideo] = useState('')
  const [fileName, setFileName] = useState('')
  const [selected, setSelected] = useState(['待机'])
  const [cells, setCells] = useState(oldMap?.cells || '')
  const [layoutSize, setLayoutSize] = useState(
    editMap && oldMap?.cells ? ctx.input!.width + 'x' + ctx.input!.height : '1536x1024',
  )
  useEffect(() => {
    let live = true
    request<Catalog>('models')
      .then((v) => {
        if (live) {
          setCatalog(v)
          setFps(v.defaults.fps)
          setFxMode(v.defaults.effects)
        }
      })
      .catch(() => ctx.notify('无法读取模型设置，请检查工作台服务'))
    return () => {
      live = false
    }
  }, [])

  const [prompt, setPrompt] = useState('')
  const [name, setName] = useState('')
  const [size, setSize] = useState(page === 'scene' ? layoutSize : animation ? '1536x1024' : '1024x1024')
  const [reference, setRef] = useState('')
  const [referenceId, setReferenceId] = useState('')
  const [picker, setPicker] = useState(false)
  const [busy, setBusy] = useState(false)
  const [choices, choose] = useState(['character', 'item', 'scene', 'effect', 'ui', 'animation'])
  const [amount, setAmount] = useState(1)
  const [details, setDetails] = useState<Record<string, string>>({})
  async function useAsset(a: Asset) {
    try {
      setRef(await source(a))
      setReferenceId(a.id)
    } catch (e) {
      ctx.notify((e as Error).message)
    }
  }
  useEffect(() => {
    if (ctx.input) void useAsset(ctx.input)
  }, [ctx.input])
  const toggle = (id: string) =>
    choose((old) => (old.includes(id) ? old.filter((v) => v !== id) : [...old, id]))

  const has = (kind: string) => (batch ? choices.includes(kind) : page === kind)
  const clip = animation && motionMode === 'video'
  const particle = page === 'effect' && fxMode === 'fx'
  const mapView = batch ? sceneView : view
  const map = has('scene') && ['俯视地图', '等距场景'].includes(mapView)
  const localMap = page === 'scene' && sceneMode === 'map' && (map || view === '无缝地形')
  const local = clip || localMap || particle
  const mapSize = batch ? '1536x1024' : size
  const terrain = layoutSize === mapSize && cells ? cells : defaultGrid(mapSize)
  const kindsToMake = batch
    ? choices.filter((k) => k !== 'animation')
    : animation
      ? []
      : Array.from({ length: local ? 1 : amount }, () => page)
  const tasks = [
    ...kindsToMake.map((kind) => ({ kind, action: '' })),
    ...(has('animation') ? selected.map((action) => ({ kind: 'animation', action })) : []),
  ]
  const count = tasks.length
  const calls = local ? 0 : tasks.filter((t) => t.kind !== 'effect' || fxMode !== 'fx').length
  const submit = async () => {
    if (clip && !video) return ctx.notify('请先上传视频')
    if (has('animation') && !clip && !reference && !has('character'))
      return ctx.notify('请提供角色图或勾选同批角色')
    if (has('animation') && !selected.length) return ctx.notify('请勾选至少一个动作')
    if (localMap && !reference) return ctx.notify('请选择已有地图底图')
    if (calls && !prompt.trim() && !reference) return ctx.notify('请输入描述或上传参考图')
    if (!count) return ctx.notify('请至少选择一种素材')
    const title = name.trim() || prompt.trim().slice(0, 14) || ctx.input?.name || fileName || view
    const items = tasks.map(({ kind, action }, i) => {
      const mode = kind === 'effect' ? fxMode : kind === 'animation' ? motionMode : localMap ? 'map' : 'ai'
      const suffix = action ? ' · ' + action : batch ? ' · ' + kinds[kind] : count > 1 ? ' · ' + (i + 1) : ''
      const itemView = batch
        ? kind === 'scene'
          ? sceneView
          : kind === 'effect'
            ? fxView
            : modules.find((v) => v.id === kind)?.views[0]
        : view
      return {
        kind,
        mode,
        action,
        name: title + suffix,
        prompt: batch ? prompt + ' ' + (details[kind] || '') : prompt,
        imageModel: catalog?.defaults.imageModel,
        videoModel: catalog?.defaults.videoModel,
        fps,
        color,
        intensity,
        keyMode,
        findCycle: cycle,
        style,
        view: itemView,
        cells: kind === 'scene' && map ? terrain : undefined,
        size: batch ? (kind === 'scene' ? '1536x1024' : '1024x1024') : size,
      }
    })
    setBusy(true)
    try {
      await request('generate', {
        items,
        reference: clip || particle ? '' : reference,
        referenceId,
        video: clip ? video : '',
        batch,
      })
      await ctx.refresh()
      ctx.go('queue')
      ctx.notify(count + ' 个任务已加入队列')
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="page-head">
        <h1>{batch ? '批量生成' : m.label}</h1>
        <button className="btn" onClick={() => ctx.go('models')}>
          模型管理
          <ChevronRight />
        </button>
      </div>
      <div className="split">
        <div className="panel stack">
          {animation && (
            <div className="chips">
              {['AI 角色动作', '处理已有视频'].map((v, i) => (
                <button
                  key={v}
                  className={clip === !!i ? 'selected' : ''}
                  onClick={() => {
                    setMotionMode(i ? 'video' : 'ai')
                    setSelected([selected[0] || '待机'])
                  }}
                >
                  {v}
                </button>
              ))}
            </div>
          )}
          {page === 'scene' && (
            <>
              <label>
                场景类型
                <select value={view} onChange={(e) => setView(e.target.value)}>
                  {m.views.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
              {view !== '横版背景' && (
                <div className="chips">
                  {['AI 生成底图', '使用已有底图'].map((v, i) => (
                    <button
                      key={v}
                      className={sceneMode === (i ? 'map' : 'ai') ? 'selected' : ''}
                      onClick={() => setSceneMode(i ? 'map' : 'ai')}
                    >
                      {v}
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
          {has('effect') && (
            <>
              <label>
                特效方式
                <select value={fxMode} onChange={(e) => setFxMode(e.target.value)}>
                  {effects.map((v, i) => (
                    <option key={v} value={v}>
                      {effectNames[i]}
                    </option>
                  ))}
                </select>
              </label>
              {fxMode === 'fx' && (
                <div className="fields">
                  <label>
                    粒子主色
                    <input type="color" value={color} onChange={(e) => setColor(e.target.value)} />
                  </label>
                  <label>
                    粒子数量 · {intensity}
                    <input
                      type="range"
                      min="4"
                      max="40"
                      value={intensity}
                      onChange={(e) => setIntensity(+e.target.value)}
                    />
                  </label>
                </div>
              )}
            </>
          )}
          <label>
            素材名称
            <input
              value={name}
              maxLength={36}
              onChange={(e) => setName(e.target.value)}
              placeholder="可选，默认取描述的前 14 个字"
            />
          </label>
          {!local && (
            <label>
              <span className="row between">
                {batch ? '统一主题' : animation ? '动作描述' : '创意描述'}
                <button
                  className="link accent"
                  onClick={() =>
                    setPrompt(
                      batch ? '春日精灵王国，以翡翠绿和金色为主色，明亮温暖，童话冒险主题' : m.example,
                    )
                  }
                >
                  <WandSparkles />
                  填入示例
                </button>
              </span>
              <textarea
                rows={4}
                maxLength={800}
                placeholder={batch ? '描述整套素材共用的世界观、配色和视觉特征' : m.example}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
              />
            </label>
          )}
          {clip ? (
            <>
              <Upload
                label={fileName || '上传 MP4、WebM、MOV 或 GIF'}
                accept="video/mp4,video/webm,video/quicktime,image/gif"
                pick={async (files) => {
                  try {
                    setVideo(await dataURL(files[0]))
                    setFileName(files[0].name)
                  } catch (e) {
                    ctx.notify((e as Error).message)
                  }
                }}
              />
              <label>
                背景处理
                <select value={keyMode} onChange={(e) => setKey(e.target.value)}>
                  <option value="auto">自动检测纯色背景</option>
                  <option value="none">保留背景</option>
                </select>
              </label>
              {['待机', '行走', '奔跑'].includes(selected[0]) && (
                <label className="row">
                  <input type="checkbox" checked={cycle} onChange={(e) => setCycle(e.target.checked)} />
                  自动选取循环片段
                </label>
              )}
              <small>
                按设定帧率读取前 64 帧，不含音频。动作名称用于选择时序策略，不会改变视频中的动作。
              </small>
            </>
          ) : (
            !particle && (
              <div>
                <div className="row between field-title">
                  {localMap ? '地图底图 · 必选' : animation ? '角色图 · 必选' : '参考图 · 可选'}
                  <button className="link" onClick={() => setPicker(true)}>
                    <Image />
                    从素材库选择
                  </button>
                </div>
                <Upload
                  preview={reference}
                  label={reference ? '更换图片' : '点击上传或拖入 PNG、JPG、WebP'}
                  pick={async (files) => {
                    try {
                      setRef(await dataURL(files[0]))
                      setReferenceId('')
                    } catch (e) {
                      ctx.notify((e as Error).message)
                    }
                  }}
                />
                {animation && (
                  <small>请使用透明或纯色背景的全身图。复杂背景可先用「角色生成」提取原画。</small>
                )}
                {reference && (
                  <button
                    className="link"
                    onClick={() => {
                      setRef('')
                      setReferenceId('')
                    }}
                  >
                    移除图片
                  </button>
                )}
              </div>
            )
          )}
          {batch && (
            <div>
              <h3>选择素材并补充描述</h3>
              <div className="stack compact">
                {modules.map((v) => (
                  <div key={v.id} className="row">
                    <label className="row">
                      <input type="checkbox" checked={has(v.id)} onChange={() => toggle(v.id)} />
                      {kinds[v.id]}
                    </label>
                    <input
                      disabled={!has(v.id) || (v.id === 'effect' && fxMode === 'fx')}
                      placeholder={v.id === 'effect' && fxMode === 'fx' ? '使用上方粒子参数' : v.example}
                      value={details[v.id] || ''}
                      onChange={(e) => setDetails({ ...details, [v.id]: e.target.value })}
                    />
                  </div>
                ))}
              </div>
            </div>
          )}
          {has('animation') && (
            <div>
              <h3>{clip ? '视频动作' : '选择动作'}</h3>
              <div className="chips">
                {actions.map((a) => (
                  <button
                    key={a}
                    className={selected.includes(a) ? 'selected' : ''}
                    onClick={() =>
                      setSelected(
                        clip
                          ? [a]
                          : selected.includes(a)
                            ? selected.filter((t) => t !== a)
                            : [...selected, a],
                      )
                    }
                  >
                    {a}
                  </button>
                ))}
              </div>
              {batch && (
                <small>
                  {has('character')
                    ? '动作使用本批次新生成的角色，角色完成后自动开始。'
                    : '请上传作为动作主体的角色图。'}
                </small>
              )}
            </div>
          )}
          {(has('animation') || (has('effect') && fxMode === 'sequence')) && <Fps value={fps} set={setFps} />}
          <div className="fields">
            {!local && (
              <label>
                美术风格
                <select value={style} onChange={(e) => setStyle(e.target.value)}>
                  {[
                    '像素风',
                    '欧美卡通',
                    '日系动漫',
                    'Q 版卡通',
                    '手绘水彩',
                    '低多边形',
                    '3D 卡通',
                    '写实奇幻',
                    '跟随参考图',
                  ].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
            )}
            {batch && has('scene') && (
              <label>
                场景类型
                <select value={sceneView} onChange={(e) => setSceneView(e.target.value)}>
                  {modules
                    .find((v) => v.id === 'scene')!
                    .views.map((v) => (
                      <option key={v}>{v}</option>
                    ))}
                </select>
              </label>
            )}
            {batch && has('effect') && (
              <label>
                特效类型
                <select value={fxView} onChange={(e) => setFxView(e.target.value)}>
                  {modules
                    .find((v) => v.id === 'effect')!
                    .views.map((v) => (
                      <option key={v}>{v}</option>
                    ))}
                </select>
              </label>
            )}
            {!batch && page !== 'scene' && !clip && (
              <label>
                {page === 'character' || animation ? '角色视角' : '素材类型'}
                <select value={view} onChange={(e) => setView(e.target.value)}>
                  {m.views.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
            )}
            {!batch &&
              !animation &&
              !particle &&
              !(page === 'effect' && fxMode === 'sequence') &&
              view !== '无缝地形' && (
                <>
                  <label>
                    输出尺寸
                    <select value={size} onChange={(e) => setSize(e.target.value)}>
                      {['1024x1024', '1536x1024', '1024x1536'].map((s) => (
                        <option value={s} key={s}>
                          {s.replace('x', ' × ')}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!local && (
                    <label>
                      生成数量
                      <select value={amount} onChange={(e) => setAmount(Number(e.target.value))}>
                        {[1, 2, 3, 4].map((s) => (
                          <option key={s} value={s}>
                            {s} 张
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </>
              )}
          </div>
          {page === 'effect' && fxMode === 'sequence' && (
            <small>每次生成 6 帧特效序列，完成后可预览并下载。</small>
          )}
          <small>
            {calls
              ? 'Codex · ' + calls + ' 次图片生成。描述和参考图会发送至 Codex，使用本机 ChatGPT 订阅额度。'
              : '在本机处理，不调用图片或视频模型。'}
          </small>
          <button
            className="btn primary"
            disabled={busy || !catalog || ctx.role === 'viewer'}
            onClick={submit}
          >
            {busy ? <LoaderCircle className="spin" /> : <Sparkles />}
            {batch ? '批量生成' : clip ? '处理视频' : localMap ? '构建地图资源' : '开始生成'}
            {count > 1 ? ' · ' + count : ''}
          </button>
        </div>
        <div className="stack">
          {map && (
            <Board
              size={mapSize}
              cells={terrain}
              background={localMap ? reference : ''}
              onChange={(v) => {
                setCells(v)
                setLayoutSize(mapSize)
              }}
            />
          )}
          <div className="tip" style={{ backgroundColor: batch ? '#fff0de' : m.color }}>
            <img src={'/art/' + (batch ? 'item' : page) + '.webp'} alt="" />
            <h2>{batch ? '成套创作' : animation ? '动作资源包' : map ? '地图资源包' : '创作提示'}</h2>
            <p>
              {batch
                ? '同一主题下生成角色、动作和其他素材。所有任务完成后，可在任务队列下载整套资源。'
                : animation
                  ? '待机、行走和奔跑按循环处理，跳跃、施法和受击按单次动作处理。AI 路径绘制六帧动作，生成图集、GIF、透明 WebM 和引擎清单。请检查帧间连贯性。'
                  : map
                    ? '按网格拆分地面、道路、水域和障碍。导出分层 PNG、碰撞和导航、Tiled、Godot、LDtk 与可试玩网页。请核对画面与格子是否吻合。'
                    : page === 'scene' && view === '无缝地形'
                      ? '镜像拼接为 1024 × 1024 的四向平铺纹理，资源包内附重复效果预览。'
                      : particle
                        ? '程序化绘制，不使用图片模型。输出 12 帧粒子动画、特效参数和可在网页中调用的运行时模块。'
                        : page === 'scene'
                          ? '生成完整背景。需要碰撞和导航数据时请选择俯视地图或等距场景。'
                          : '描述主体的外形、材质、配色与细节。可单独上传参考图。系统会尝试移除纯色背景，生成透明 PNG。'}
            </p>
          </div>
          <div className="panel stack">
            <div className="row between">
              <h3>{batch ? '最近素材' : '相关素材'}</h3>
              <button className="link" onClick={() => ctx.go('queue')}>
                任务队列
                <ChevronRight />
              </button>
            </div>
            <Gallery
              ctx={ctx}
              items={latest(ctx.assets)
                .filter((a) => batch || a.kind === page)
                .slice(0, 4)}
            />
          </div>
        </div>
      </div>
      {picker && <Picker ctx={ctx} close={() => setPicker(false)} onPick={useAsset} />}
    </>
  )
}

const status: Record<string, string> = {
  queued: '排队中',
  running: '生成中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
export function Queue({ ctx }: { ctx: Context }) {
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const jobs = ctx.jobs.filter((j) => !filter || j.status === filter)
  async function action(op: string, id: string) {
    setBusy(true)
    try {
      await request(op, { id })
      await ctx.refresh()
      setFilter('')
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="page-head">
        <h1>任务队列</h1>
        <button className="btn" onClick={() => ctx.go('batch')}>
          <Layers />
          批量生成
        </button>
      </div>
      <div className="chips">
        {['', ...Object.keys(status)].map((s) => (
          <button className={s === filter ? 'selected' : ''} key={s} onClick={() => setFilter(s)}>
            {status[s] || '全部'}
          </button>
        ))}
      </div>
      <section className="panel">
        {jobs.length === 0 ? (
          <div className="empty">
            <ClipboardList />
            暂无{status[filter]}任务
            <button className="btn primary" onClick={() => ctx.go('character')}>
              生成角色
            </button>
          </div>
        ) : (
          jobs.map((j) => {
            const asset = ctx.assets.find((a) => a.id === j.asset)
            return (
              <div key={j.id} className="job row">
                <img src={asset ? file(asset, true) : '/art/' + j.kind + '.webp'} alt="" />
                <div className="grow">
                  <strong>{j.name}</strong>
                  <small>
                    {kinds[j.kind]} · {clock(j.created)} {j.batch && ' · 同批 ' + j.batch.slice(0, 6)}{' '}
                    {j.parent && ' · 关联角色'} {j.stage && j.stage !== 'blocked' && ' · ' + j.stage}
                  </small>
                  {j.qc && (
                    <small>
                      {j.qc === 'fail' ? (
                        <span className="error">质检未通过 · </span>
                      ) : j.qc === 'warn' ? (
                        '质检有提示 · '
                      ) : (
                        ''
                      )}
                      {j.verdict === 'accepted' ? '已确认' : j.verdict === 'revise' ? '需修改' : '待人工确认'}
                    </small>
                  )}
                  {j.packaged ? <Bundle job={j} ctx={ctx} /> : null}
                  {j.error && <small className="error">{j.error}</small>}
                </div>
                <span className={'row ' + j.status}>
                  {j.status === 'running' ? (
                    <LoaderCircle className="spin" />
                  ) : j.status === 'done' ? (
                    <Check />
                  ) : j.error ? (
                    <CircleAlert />
                  ) : null}
                  {status[j.status]}
                </span>
                {asset ? (
                  <button className="btn" onClick={() => ctx.inspect(asset)}>
                    查看素材
                  </button>
                ) : (
                  j.status !== 'done' &&
                  ctx.role !== 'viewer' && (
                    <button
                      className="btn"
                      disabled={busy || !!j.cancel_requested}
                      onClick={() =>
                        action(['queued', 'running'].includes(j.status) ? 'cancel' : 'retry', j.id)
                      }
                    >
                      {j.cancel_requested
                        ? '停止中'
                        : ['queued', 'running'].includes(j.status)
                          ? '取消任务'
                          : '重新提交'}
                    </button>
                  )
                )}
              </div>
            )
          })
        )}
      </section>
    </>
  )
}
