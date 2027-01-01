import { Rooms } from './Rooms'
import { ParticlePreview } from './LiveView'
import { Activity, TaskActions } from './Activity'
import { useDrafts, type Form } from './Drafts'
import { WorkshopLinks } from './Atelier'
import { Preflight, useUpload, useDimensions, mapIssue, friendly } from './Preflight'
import { PresetFields } from './Templates'
import { styles, type Options } from './catalog'
import { Board, Bundle, Fps, omniModel, actions, defaultGrid, effects, effectNames, type Catalog } from './Production'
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
  modules,
  request,
  kinds,
  clock,
  file,
} from './core'

export function Generate({ ctx, page, form }: { ctx: Context; page: string; form: Form }) {
  const { field, pro } = form
  const batch = page === 'batch',
    animation = page === 'animation'
  const m = modules.find((x) => x.id === page) || modules[0]
  const draft = ctx.draft
  const [options, pickOptions] = field<Options>('options', draft?.templates || {})
  const [style, setStyle] = field('style', draft?.style || (animation ? '跟随参考图' : '像素风'))

  const editMap = page === 'scene' && ctx.input?.kind === 'scene'
  const oldMap = editMap ? ctx.jobs.find((j) => j.asset === ctx.input?.id) : undefined
  const [view, setView] = field('view', draft?.view || (editMap ? '俯视地图' : m.views[0]))
  const [sceneView, setSceneView] = field('sceneView', '俯视地图')
  const [fxView, setFxView] = field('fxView', '爆炸特效')
  const [sceneMode, setSceneMode] = field('sceneMode', editMap || draft?.mode === 'map' ? 'map' : 'ai')
  const [motionMode, setMotionMode] = field('motionMode', draft?.mode === 'video' ? 'video' : 'ai')
  const [catalog, setCatalog] = useState<Catalog>()
  const [failure, report] = useState('')
  const [loadError, fail] = useState('')
  const [fxMode, setFxMode] = field(
    'fxMode',
    (page === 'effect' && draft?.mode) || catalog?.defaults.effects || 'sequence',
  )
  const [playback, setPlayback] = field('playback', 'auto')
  const [fps, setFps] = field('fps', draft?.fps || catalog?.defaults.fps || 10)
  const [color, setColor] = field('color', '#fe7b38')
  const [intensity, setIntensity] = field('intensity', 16)
  const [imageModel, chooseImage] = field('imageModel', catalog?.defaults.imageModel || 'codex-image_gen')
  const [videoModel, chooseVideo] = field('videoModel', catalog?.defaults.videoModel || 'sprite')
  const [omni, setOmni] = field('omni', { seconds: 4, resolution: '720p', pin: false })
  const [cycle, setCycle] = field('cycle', false)
  const [keyMode, setKey] = field('keyMode', 'auto')
  const [video, setVideo] = field('video', '')
  const [fileName, setFileName] = field('fileName', '')
  const [selected, setSelected] = field('selected', [draft?.action || '待机'])
  const [split, setSplit] = field('split', oldMap?.split || 0)
  const [cells, setCells] = field('cells', draft?.cells || oldMap?.cells || '')
  const [layoutSize, setLayoutSize] = field(
    'layoutSize',
    draft?.cells && draft.size
      ? draft.size
      : editMap && oldMap?.cells
        ? ctx.input!.width + 'x' + ctx.input!.height
        : '1536x1024',
  )
  useEffect(() => {
    let live = true
    request<Catalog>('models')
      .then((v) => {
        if (live) {
          setCatalog(v)
        }
      })
      .catch(() => fail('无法读取模型设置，请检查服务连接并刷新页面。'))
    return () => {
      live = false
    }
  }, [])

  const [prompt, setPrompt] = field('prompt', draft?.prompt || '')
  const [name, setName] = field('name', draft?.name || '')
  const [size, setSize] = field(
    'size',
    draft?.size || (page === 'scene' ? layoutSize : animation ? '1536x1024' : '1024x1024'),
  )
  const [reference, setRef] = field('reference', '')
  const [referenceId, setReferenceId] = field('referenceId', '')
  const [picker, setPicker] = useState(false)
  const [busy, setBusy] = useState(false)
  const [choices, choose] = field('choices', ['character', 'item', 'scene', 'effect', 'ui', 'animation'])
  const [requested, setAmount] = field('amount', 1)
  const [details, setDetails] = field<Record<string, string>>('details', {})
  const picture = useUpload()
  const movie = useUpload()
  function useAsset(file?: Asset | File) {
    return picture.read(file, (data) => {
      setRef(data)
      setReferenceId(file instanceof File ? '' : file?.id || '')
      report('')
    })
  }
  useEffect(() => {
    if (form.has('reference')) return
    if (ctx.input) void useAsset(ctx.input)
    else if (draft?.reference) void useAsset(ctx.assets.find((x) => x.id === draft.reference))
  }, [])
  const toggle = (id: string) =>
    choose((old) => (old.includes(id) ? old.filter((v) => v !== id) : [...old, id]))

  const has = (kind: string) => (batch ? choices.includes(kind) : page === kind)
  const clip = animation && motionMode === 'video'
  const particle = page === 'effect' && fxMode === 'fx'
  const mapView = batch ? sceneView : view
  const map = has('scene') && ['俯视地图', '等距场景'].includes(mapView)
  const localMap = page === 'scene' && sceneMode === 'map' && (map || view === '无缝地形')
  const local = clip || localMap || particle
  const frozen = draft?.replay ? draft.snapshots || [] : []
  const presets = frozen.length
    ? [
        ...frozen.map((p) => ({ ...p, name: p.name + ' · 原任务 v' + p.version })),
        ...ctx.presets.filter((p) => !frozen.some((item) => item.id === p.id)),
      ]
    : ctx.presets
  const preset = presets.find((p) => p.id === options.style && !local)
  const mapSize = preset?.size || (batch ? '1536x1024' : size)
  const terrain = layoutSize === mapSize && cells ? cells : defaultGrid(mapSize)
  const adjustable =
    !batch && !animation && !particle && !(page === 'effect' && fxMode === 'sequence') && view !== '无缝地形'
  const amount = adjustable ? requested : 1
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
  const videoCalls = !clip && has('animation') && videoModel !== 'sprite' ? selected.length : 0
  const useOmni = videoCalls > 0 && videoModel === omniModel
  const omniSummary = omni.seconds + ' 秒 · ' + omni.resolution + (omni.pin ? ' · 原画固定尾帧' : '')
  const imageCalls = calls - videoCalls
  const unavailable = [...(imageCalls ? [imageModel] : []), ...(videoCalls ? [videoModel] : [])].find(
    (id) => !catalog?.models.find((m) => m.id === id)?.enabled,
  )
  const paidModels = [
    ...Array(imageModel === 'codex-image_gen' ? 0 : imageCalls).fill(imageModel),
    ...Array(videoCalls).fill(videoModel),
  ] as string[]
  const summary = [...new Set(paidModels)]
    .map((model) => model + ' × ' + paidModels.filter((p) => p === model).length)
    .join('、')
  const { error: imageError } = useDimensions(clip || particle ? '' : reference)
  const overBudget = catalog?.providers.find(
    (p) => paidModels.filter((m) => m.startsWith(p.id + '/')).length > p.remaining,
  )
  const model = catalog?.models.find((m) => m.id === unavailable)
  const missingPreset = Object.entries(options).some(
    ([k, id]) =>
      id &&
      (k === 'flow' || (!local && (k !== 'profile' || has('character') || has('animation')))) &&
      !presets.some((p) => p.id === id),
  )
  function check(): string {
    if (ctx.role === 'viewer') return '当前账号仅可查看，请联系项目管理员开通编辑权限。'
    if (!catalog) return loadError || '正在读取模型设置…'
    if (missingPreset) return '已有模板被移除，请重新选择模板或清空该项。'
    if (clip && movie.issue) return movie.issue
    if (!clip && !particle && picture.issue) return picture.issue
    if (imageError) return imageError
    if (clip && !catalog.clip) return '本机缺少 FFmpeg，请安装后再处理视频。'
    if (useOmni && omni.pin && omni.seconds > 10) return '固定尾帧时，请将视频时长改为 10 秒以内。'
    if (clip && !video) return '请上传 MP4、MOV、WebM 或 GIF。'
    if (has('animation') && !selected.length) return '请至少选择一个动作。'
    if (has('animation') && !clip && !reference && !options.profile && !has('character'))
      return '请上传角色全身图，或选择角色档案' + (batch ? '、勾选同批角色。' : '。')
    if (has('animation') && playback === 'pingpong' && selected.some((a) => a !== '待机'))
      return '往返播放仅支持待机，请调整动作或播放模式。'
    if (!count) return '请至少选择一种素材。'
    if (localMap && !reference) return '请上传地图底图，或从素材库选择。'
    if (calls && !prompt.trim() && !reference && !options.prompt && !options.style) {
      const empty = tasks.find(
        (t) =>
          !(t.kind === 'effect' && fxMode === 'fx') &&
          !(options.profile && ['character', 'animation'].includes(t.kind)) &&
          !(t.kind === 'animation' && has('character')) &&
          !details[t.kind]?.trim(),
      )
      if (empty)
        return batch ? '请填写统一主题或补充' + kinds[empty.kind] + '描述。' : '请输入描述或上传参考图。'
    }
    if (map) {
      const problem = mapIssue(terrain, Number(mapSize.split('x')[0]) / 64)
      if (problem) return problem
    }
    if (unavailable === 'codex-image_gen')
      return 'Codex 尚未就绪，请在服务端使用 ChatGPT 登录，再到模型管理重新检测。'
    if (unavailable)
      return (
        (model?.label || unavailable) + ' · ' + (model?.reason || '已下线') + '，请在专业模式中重新选择模型。'
      )
    if (overBudget) return overBudget.name + ' 仅剩 ' + overBudget.remaining + ' 次请求，请减少生成数量。'
    if (
      imageCalls &&
      catalog.models.find((m) => m.id === imageModel)?.editOnly &&
      !reference &&
      !preset?.reference &&
      tasks.some(
        (t) =>
          !(t.kind === 'effect' && fxMode !== 'ai') &&
          t.kind !== 'animation' &&
          !(t.kind === 'scene' && map) &&
          !(t.kind === 'character' && options.profile),
      )
    )
      return '该模型仅支持编辑，请上传参考图或在专业模式选择其他模型。'
    return ''
  }
  const issue = check()
  const output = batch
    ? '预计创建 ' + count + ' 项任务'
    : animation
      ? '输出 ' + count + ' 组动作图集与动画预览'
      : map
        ? '输出地图、碰撞与导航资源包'
        : particle
          ? '输出 12 帧粒子动画'
          : page === 'effect' && fxMode === 'sequence'
            ? '输出 6 帧特效图集'
            : '输出 ' + count + ' 张 PNG · ' + (view === '无缝地形' ? '1024x1024' : preset?.size || size)
  const submit = async () => {
    if (busy || issue) return
    report('')
    const title = name.trim() || prompt.trim().slice(0, 14) || ctx.input?.name || fileName || view
    const items = tasks.map(({ kind, action }, i) => {
      const mode = kind === 'effect' ? fxMode : kind === 'animation' ? motionMode : localMap ? 'map' : 'ai'
      const suffix =
        action && !title.endsWith(' · ' + action)
          ? ' · ' + action
          : batch
            ? ' · ' + kinds[kind]
            : count > 1
              ? ' · ' + (i + 1)
              : ''
      const itemView = batch
        ? kind === 'scene'
          ? sceneView
          : kind === 'effect'
            ? fxView
            : modules.find((v) => v.id === kind)?.views[0]
        : view
      return {
        kind,
        styleId: mode === 'ai' || mode === 'sequence' ? options.style : undefined,
        profileId:
          (kind === 'character' || (kind === 'animation' && !has('character'))) && mode === 'ai'
            ? options.profile
            : undefined,
        promptId: local || mode === 'fx' ? undefined : options.prompt,
        flowId: options.flow,
        revisionOf: draft?.revisionOf,
        replay: draft?.replay,
        mode,
        action,
        name: title + suffix,
        prompt: batch ? prompt + ' ' + (details[kind] || '') : prompt,
        imageModel:
          ['map', 'video', 'fx'].includes(mode) || (kind === 'animation' && videoModel !== 'sprite')
            ? undefined
            : imageModel,
        videoModel: kind === 'animation' && mode !== 'video' ? videoModel : undefined,
        omni: kind === 'animation' && useOmni ? omni : undefined,
        fps,
        color,
        intensity,
        keyMode,
        playback: kind === 'animation' ? playback : 'auto',
        findCycle: cycle,
        style,
        view: itemView,
        split: kind === 'scene' && map ? split : 0,
        cells: kind === 'scene' && map ? terrain : undefined,
        size: batch ? (kind === 'scene' ? '1536x1024' : '1024x1024') : size,
      }
    })
    if (
      paidModels.length &&
      !window.confirm(
        '确认提交 ' +
          paidModels.length +
          ' 次付费请求？\n' +
          summary +
          (useOmni ? '\n每个动作 ' + omniSummary : '') +
          '\n提示词和参考图将发送给所选服务商，费用按其账单结算。',
      )
    )
      return
    setBusy(true)
    try {
      const { ids } = await request<{ ids: string[] }>('generate', {
        requestId: form.requestId,
        paidModels,
        items,
        reference: clip || particle ? '' : reference,
        referenceId,
        video: clip ? video : '',
        batch,
      })
      await form.finish(ids, { imageModel, videoModel, fxMode, fps })
      await ctx.refresh()
      ctx.go('queue')
      ctx.notify(count + ' 个任务已加入队列')
    } catch (e) {
      report(friendly(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="page-head">
        <h1>{batch ? '批量生成' : m.label}</h1>
        {batch && (
          <button className="btn" onClick={() => ctx.go('spreadsheet')}>
            导入 Excel
          </button>
        )}
        <button className="btn" onClick={() => ctx.launch('models', { from: page })}>
          模型管理
          <ChevronRight />
        </button>
      </div>
      <WorkshopLinks
        blocked={!!picture.issue || !!imageError}
        page={page}
        ctx={ctx}
        image={reference}
        name={name}
        prompt={prompt}
        fps={fps}
      />
      {form.controls}
      <div className="split">
        <div className="panel stack" inert={busy} onChange={() => report('')}>
          {draft?.revisionOf && (
            <small className="paid-note">本次生成将保存为原素材的新版本，保留已审核的旧版。</small>
          )}
          {draft?.feedback && (
            <div className="review-event">
              <p>上次审核意见 · {draft.feedback}</p>
              {!local && (
                <button
                  className="link"
                  disabled={
                    prompt.includes(draft.feedback) || prompt.length + draft.feedback.length + 1 > 1200
                  }
                  onClick={() => setPrompt([prompt, draft.feedback].filter(Boolean).join('\n'))}
                >
                  追加到描述
                </button>
              )}
            </div>
          )}
          {(pro || missingPreset || Object.values(options).some(Boolean)) && (
            <PresetFields
              ctx={{ ...ctx, presets }}
              value={options}
              change={pickOptions}
              character={!local && (has('character') || has('animation'))}
              local={local}
              onPrompt={setPrompt}
            />
          )}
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
                  aria-label="填入示例"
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
                pick={([file]) =>
                  movie.read(
                    file,
                    (data) => {
                      setVideo(data)
                      setFileName(file.name)
                    },
                    true,
                  )
                }
              />
              {pro && (
                <label>
                  背景处理
                  <select value={keyMode} onChange={(e) => setKey(e.target.value)}>
                    <option value="auto">自动检测纯色背景</option>
                    <option value="none">保留背景</option>
                  </select>
                </label>
              )}
              {pro && ['待机', '行走', '奔跑'].includes(selected[0]) && (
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
                  {localMap
                    ? '地图底图 · 必选'
                    : animation
                      ? options.profile
                        ? '已使用角色档案原画'
                        : '角色图 · 必选'
                      : '参考图 · 可选'}
                  <button className="link" onClick={() => setPicker(true)}>
                    <Image />
                    从素材库选择
                  </button>
                </div>
                <Upload
                  preview={reference}
                  label={reference ? '更换图片' : '点击上传或拖入 PNG、JPG、WebP'}
                  pick={([file]) => useAsset(file)}
                />
                {animation && (
                  <small>请使用透明或纯色背景的全身图。复杂背景可先用「角色生成」提取原画。</small>
                )}
                {(reference || picture.issue) && (
                  <button
                    className="link"
                    onClick={() => {
                      picture.cancel()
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
          {has('animation') && (
            <label>
              播放模式
              <select value={playback} onChange={(e) => setPlayback(e.target.value)}>
                <option value="auto">跟随动作</option>
                <option value="cycle">循环</option>
                <option value="oneshot">单次 · 停在末帧</option>
                <option value="pingpong" disabled={selected.some((a) => a !== '待机')}>
                  往返 · 仅待机
                </option>
              </select>
              {playback === 'pingpong' && <small>使用完整片段，折返时不重复首尾帧。</small>}
            </label>
          )}
          {pro && (has('animation') || (has('effect') && fxMode === 'sequence')) && (
            <Fps value={fps} set={setFps} />
          )}
          <div className="fields">
            {!local && (
              <label>
                美术风格
                <select
                  disabled={!!preset?.baseStyle}
                  value={preset?.baseStyle || style}
                  onChange={(e) => setStyle(e.target.value)}
                >
                  {styles.map((s) => (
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
            {pro && adjustable && (
              <>
                <label>
                  输出尺寸
                  <select
                    disabled={!!preset?.size}
                    value={preset?.size || size}
                    onChange={(e) => setSize(e.target.value)}
                  >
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
          {pro && !!imageCalls && (
            <label>
              本次图片模型
              <select value={imageModel} onChange={(e) => chooseImage(e.target.value)}>
                {catalog?.models
                  .filter((m) => m.kind === 'image')
                  .map((m) => (
                    <option key={m.id} disabled={!m.enabled} value={m.id}>
                      {m.provider} · {m.label}
                      {m.notice && ' · ' + m.notice}
                      {m.id !== 'codex-image_gen' ? ' · 付费' : ''}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {(pro || videoModel !== 'sprite') && has('animation') && !clip && (
            <label>
              本次动作生成方式
              <select value={videoModel} onChange={(e) => chooseVideo(e.target.value)}>
                <option value="sprite">图片序列 · 六帧关键姿势</option>
                {catalog?.models
                  .filter((m) => m.kind === 'video')
                  .map((m) => (
                    <option key={m.id} disabled={!m.enabled} value={m.id}>
                      {m.provider} · {m.label}
                      {m.notice && ' · ' + m.notice} · 付费
                    </option>
                  ))}
              </select>
            </label>
          )}
          {useOmni && (
            <>
              <div className="row wrap">
                <label>
                  视频时长
                  <select value={omni.seconds} onChange={(e) => setOmni({ ...omni, seconds: +e.target.value })}>
                    {Array.from({ length: 13 }, (_, i) => i + 3).map((n) => (
                      <option key={n} value={n} disabled={omni.pin && n > 10}>{n} 秒</option>
                    ))}
                  </select>
                </label>
                <label>
                  视频分辨率
                  <select value={omni.resolution} onChange={(e) => setOmni({ ...omni, resolution: e.target.value })}>
                    <option>720p</option>
                    <option>1080p</option>
                  </select>
                </label>
              </div>
              <label className="row">
                <input type="checkbox" checked={omni.pin}
                  onChange={(e) => setOmni({ ...omni, pin: e.target.checked })} />
                使用原画固定尾帧（最长 10 秒）
              </label>
              <small>按输出秒数计费，分辨率会影响费用。抽帧时自动裁掉补边，保留无声原片。</small>
            </>
          )}
        </div>
        <div className="stack">
          <div className="panel stack compact order-summary">
            <h2>生成确认</h2>
            {useOmni && (
              <small>
                每个动作 {omniSummary}，按 {Math.min(fps, Math.floor(64 / omni.seconds))} FPS 抽取最多 64 帧。
              </small>
            )}
            {!!videoCalls && !useOmni && (
              <small>
                每个动作生成一个 720p 视频，按模型支持的时长选用最接近 4 秒的选项。保留无声 MP4，并提取最多 64
                帧。
              </small>
            )}
            {!!imageCalls && imageModel === 'codex-image_gen' && (
              <small>Codex · {imageCalls} 次生图，使用本机 ChatGPT 订阅额度。</small>
            )}
            {!!paidModels.length && (
              <small className="paid-note">付费请求 · {summary}。实际费用以供应商账单为准。</small>
            )}
            {!calls && <small>在本机处理，不调用图片或视频模型。</small>}
            {!pro && <small>切换到专业模式可调整更多参数，已选设置会保留。</small>}
            <Preflight issue={issue} error={failure} output={output} />
            <button className="btn primary" disabled={busy || !!issue} onClick={submit}>
              {busy ? <LoaderCircle className="spin" /> : <Sparkles />}
              {batch ? '批量生成' : clip ? '处理视频' : localMap ? '构建地图资源' : '开始生成'}
              {count > 1 ? ' · ' + count : ''}
            </button>
          </div>
          {particle && <ParticlePreview view={view} prompt={prompt} color={color} intensity={intensity} />}
          {map && (
            <div className="panel">
              <Rooms key={terrain + split} cells={terrain} size={mapSize} split={split} set={setSplit} />
            </div>
          )}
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
                  ? '默认循环播放待机、行走和奔跑，跳跃、施法和受击默认单次播放。可选择图片序列、付费图生视频或本地视频，生成图集、GIF、WebM 和引擎清单。请检查帧间连贯性。'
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
  active: '进行中',
  queued: '排队中',
  running: '生成中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
export function Queue({ ctx }: { ctx: Context }) {
  const { rows, resume } = useDrafts(ctx)
  const [filter, setFilter] = useState(ctx.draft?.filter || '')
  const [busy, setBusy] = useState(false)
  const [query, search] = useState('')
  const jobs = ctx.jobs.filter(
    (j) =>
      (!filter || j.status === filter || (filter === 'active' && ['queued', 'running'].includes(j.status))) &&
      [j.name, j.batch, j.model, j.brief, j.id].join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  )
  async function action(op: string, id: string) {
    const job = ctx.jobs.find((j) => j.id === id)
    const paidModels = op === 'retry' && job?.paid ? [job.model] : []
    if (
      paidModels.length &&
      !window.confirm('重试将优先复用已保存的结果，可能重新发起 1 次付费请求。确认使用 ' + job?.model + '？')
    )
      return
    setBusy(true)
    try {
      await request(op, { id, paidModels })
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
        <TaskActions ctx={ctx} jobs={jobs} />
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
      <div className="queue-search">
        <input
          type="search"
          placeholder="搜索任务、描述、模型或批次"
          aria-label="搜索任务"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
        <small>{jobs.length} 项</small>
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
            const saved = j.status === 'failed' && rows.find((e) => e.submitted?.includes(j.id))
            return (
              <div key={j.id} className="job row">
                <img src={asset ? file(asset, true) : '/art/' + j.kind + '.webp'} alt="" />
                <div className="grow">
                  <strong>{j.name}</strong>
                  <small>
                    {kinds[j.kind]} · {clock(j.created)} {j.batch && ' · 同批 ' + j.batch.slice(0, 6)}{' '}
                    {j.batch && (
                      <button
                        className="link"
                        onClick={() => {
                          search(j.batch)
                          setFilter('')
                        }}
                      >
                        查看同批
                      </button>
                    )}{' '}
                    {j.parent && ' · 关联角色'} {j.stage && j.stage !== 'blocked' && ' · ' + j.stage}
                  </small>
                  {j.model && (
                    <small>
                      {j.paid ? '付费 · ' : ''}
                      {j.model}
                    </small>
                  )}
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
                  <Activity ctx={ctx} job={j} />
                  {j.packaged ? <Bundle job={j} ctx={ctx} /> : null}
                  {j.error && <small className="error">{j.error}</small>}
                  {saved && ctx.role !== 'viewer' && (
                    <button className="link accent" onClick={() => resume(saved)}>
                      {saved.submitted!.length > 1 ? '修改原批次' : '修改后重试'}
                    </button>
                  )}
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
