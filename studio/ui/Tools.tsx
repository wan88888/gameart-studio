import { sequence } from './Timing'
import type { Timing } from './core'
import { LiveView } from './LiveView'
import type { Form } from './Drafts'
import { WorkshopLinks } from './Atelier'
import { SpritePreview } from './SpritePreview'
import { useEffect, useState } from 'react'
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Download,
  FolderOpen,
  LoaderCircle,
  Pause,
  Play,
  Save,
  Scissors,
  Sparkles,
} from 'lucide-react'
import {
  type Asset,
  type Context,
  type Grid,
  Picker,
  Upload,
  dataURL,
  download,
  request,
  source,
  tools,
  DownloadButton,
} from './core'

type Result = Omit<Grid, 'fps'> & { source: string }
const blank: Result = { source: '', cols: 1, rows: 1, count: 1 }
export function Tools({ ctx, page, form }: { ctx: Context; page: string; form: Form }) {
  const { field } = form
  const process = page === 'process',
    preview = page === 'preview'
  const [merge, setMerge] = field('merge', false)
  const [result, setResult] = field<Result>('result', blank)
  const [original, setOriginal] = field('original', '')
  const [parts, setParts] = field<string[]>('parts', [])
  const [name, setName] = field('name', '')
  const [origin, setOrigin] = field<Asset | undefined>('origin', undefined)
  const [picker, setPicker] = useState(false)
  const [scale, setScale] = field('scale', 100)
  const [tolerance, setTolerance] = field('tolerance', 32)
  const [cutout, setCutout] = field('cutout', true)
  const [trim, setTrim] = field('trim', true)
  const [unpremultiply, correctAlpha] = field('unpremultiply', false)
  const [pixel, setPixel] = field('pixel', true)
  const [busy, setBusy] = useState(false)
  const [cursor, setFrame] = useState(0)
  const [policy, setPolicy] = field<Timing['policy']>('policy', 'cycle')
  const [times, setTimes] = field<number[]>('times', [])
  const [gifScale, scaleGif] = field('gifScale', 1)
  const [gifPlays, repeatGif] = field('gifPlays', 0)
  const [gifBackground, bgGif] = field('gifBackground', '')
  const [playing, setPlaying] = useState(preview)
  const [fps, setFps] = field('fps', 10)
  const [dims, setDims] = useState([0, 0])
  const [dirty, setDirty] = field('dirty', false)
  const { rows, cols, count } = result
  const url = result.source
  const fw = Math.floor(dims[0] / cols),
    fh = Math.floor(dims[1] / rows)
  const valid = count >= 1 && count <= rows * cols && cols * rows <= 256 && fw > 0 && fh > 0
  const order = sequence(valid ? count : 1, policy)
  const frame = order[cursor] ?? 0
  const ms =
    times.length === count
      ? times
      : order.slice(0, count).map((_, i) => Math.round(((i + 1) * 1000) / fps) - Math.round((i * 1000) / fps))
  const timing =
    preview && valid
      ? { policy, durationsMs: ms }
      : !merge &&
          origin?.count === count &&
          origin.cols === cols &&
          origin.rows === rows &&
          origin.fps === fps
        ? origin.timing
        : undefined
  function reset(t?: Timing | null) {
    setFrame(0)
    setPolicy(t?.policy || 'cycle')
    setTimes(t?.durationsMs || [])
    repeatGif(t?.policy === 'oneshot' ? 1 : 0)
  }
  async function run(fn: () => Promise<void>) {
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      ctx.notify((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (!playing || !url || !preview || !valid || count < 2) return
    const timer = setTimeout(
      () => {
        if (policy === 'oneshot' && cursor === count - 1) setPlaying(false)
        else setFrame((cursor + 1) % order.length)
      },
      Math.max(10, ms[frame]),
    )
    return () => clearTimeout(timer)
  }, [playing, count, fps, url, valid, preview, cursor, policy, times])
  useEffect(() => {
    if (!url) return
    const img = new Image()
    img.onload = () => setDims([img.width, img.height])
    img.src = url
    return () => {
      img.onload = null
    }
  }, [url])
  useEffect(() => {
    if (ctx.input && !form.has('result')) load(ctx.input)
  }, [ctx.input])
  function load(a: Asset) {
    void run(async () => {
      const src = await source(a)
      setOrigin(a)
      setOriginal(src)
      setName(a.name)
      if (process && a.count > 1) {
        setTrim(false)
        setCutout(false)
      }
      setFps(a.fps)
      reset(a.timing)
      setDirty(process)
      setResult(
        process ? { ...blank, source: src } : { source: src, cols: a.cols, rows: a.rows, count: a.count },
      )
    })
  }
  function pick(files: File[]) {
    void run(async () => {
      const f = files[0]
      const video = preview && (f.type.startsWith('video/') || f.type === 'image/gif')
      const src = await dataURL(f)
      if (files.reduce((sum, x) => sum + x.size, 0) > 35 * 1024 * 1024)
        throw Error('请将上传文件总量控制在 35 MB 内')
      const sources = merge ? await Promise.all(files.map(dataURL)) : []
      const next = video
        ? await request<Result>('tool', { op: 'clip', source: src, fps })
        : merge
          ? await request<Result>('tool', { op: 'merge', sources, cols: Math.ceil(Math.sqrt(files.length)) })
          : process
            ? { ...blank, source: src }
            : await request<Result>('tool', { op: 'detect', source: src })
      setParts(sources)
      setOrigin(undefined)
      setOriginal(video ? '' : src)
      setName(f.name.replace(/\.[^.]+$/, '') + (merge ? ' · 合图' : ''))
      reset()
      setResult(next)
      setDirty(process)
    })
  }
  function changeGrid(c: number, r: number) {
    setResult({ ...result, cols: c, rows: r, count: c * r })
    reset()
    setDirty(merge)
  }
  const [live, setLive] = useState<Result>()
  const [liveError, warn] = useState('')
  useEffect(() => {
    let current = true
    setLive(undefined)
    warn('')
    if (!process || !original || !dirty) return
    const timer = setTimeout(() => {
      request<Result>('tool', {
        op: 'process',
        source: original,
        scale,
        trim,
        cutout,
        pixel,
        tolerance,
        unpremultiply,
      })
        .then((v) => {
          if (current) setLive(v)
        })
        .catch((e) => {
          if (current) warn(e.message)
        })
    }, 280)
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [process, original, scale, trim, cutout, pixel, tolerance, unpremultiply, dirty])
  function apply() {
    void run(async () => {
      const next =
        process && live
          ? { ...live }
          : await request<Result>(
              'tool',
              merge
                ? { op: 'merge', sources: parts, cols }
                : { op: 'process', source: original, scale, trim, cutout, pixel, tolerance, unpremultiply },
            )
      if (process && origin && !trim) {
        next.cols = origin.cols
        next.rows = origin.rows
        next.count = origin.count
      }
      setResult(next)
      setDirty(false)
      ctx.notify(merge ? '合图完成' : '已更新预览')
    })
  }
  function save(version: boolean) {
    void run(async () => {
      await request('save', {
        ...result,
        timing,
        name,
        fps,
        kind: version ? origin?.kind : process ? 'image' : preview ? 'animation' : 'sheet',
        origin: origin?.id,
        family: version ? origin?.family : undefined,
      })
      await form.finish()
      await ctx.refresh()
      ctx.notify(version ? '已保存新版本' : '已保存到素材库')
      ctx.go('library')
    })
  }
  function output(op: string) {
    void run(async () => {
      const res = await fetch('/api/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...result, op, fps, timing, gifScale, gifPlays, gifBackground }),
      })
      if (!res.ok) throw Error((await res.json()).error)
      const blob = URL.createObjectURL(await res.blob())
      download(blob, name + (op === 'engine' ? '-engine.zip' : '.' + op))
      setTimeout(() => URL.revokeObjectURL(blob), 10000)
    })
  }
  function step(n: number) {
    setPlaying(false)
    setFrame((n + count) % count)
  }
  const sample = ctx.assets.find((a) => a.source === 'sample' && a.kind === 'animation')
  const still = ctx.assets.find((a) => a.source === 'sample' && a.kind === 'item')
  return (
    <>
      <div className="page-head">
        <h1>{tools.find((t) => t.id === page)?.label}</h1>
        {!merge && (
          <button className="btn" onClick={() => setPicker(true)}>
            <FolderOpen />
            从素材库选择
          </button>
        )}
      </div>
      {process && <WorkshopLinks ctx={ctx} page={page} image={url} name={name} />}
      {form.controls}
      <div className="split tool-layout">
        <div className="panel stack">
          {page === 'sheet' && (
            <div className="chips">
              {['切分图集', '合并图片'].map((s, i) => (
                <button
                  key={s}
                  className={merge === !!i ? 'selected' : ''}
                  onClick={() => {
                    if (merge !== !!i) {
                      setMerge(!!i)
                      setResult(blank)
                      setParts([])
                      setOrigin(undefined)
                      setDirty(false)
                    }
                  }}
                >
                  {s}
                </button>
              ))}
            </div>
          )}
          <Upload
            pick={pick}
            multiple={merge}
            preview={url}
            label={merge ? '选择多张图片' : preview ? '上传图集、GIF 或视频' : '上传或拖入图片'}
            accept={
              'image/png,image/jpeg,image/webp' +
              (preview ? ',image/gif,video/mp4,video/webm,video/quicktime' : '')
            }
          />
          {!url && !merge && (process ? still : sample) && (
            <button className="link accent" onClick={() => load((process ? still : sample)!)}>
              使用示例素材
              <ChevronRight />
            </button>
          )}
          {url && (
            <label>
              素材名称
              <input value={name} onChange={(e) => setName(e.target.value)} />
            </label>
          )}
          {process ? (
            <>
              <div className="stack compact" onChange={() => setDirty(true)}>
                <label className="row">
                  <input type="checkbox" checked={cutout} onChange={(e) => setCutout(e.target.checked)} />
                  自动抠图
                </label>
                <label className="row">
                  <input type="checkbox" checked={trim} onChange={(e) => setTrim(e.target.checked)} />
                  去白边与透明留白
                </label>
                <label className="row">
                  <input type="checkbox" checked={pixel} onChange={(e) => setPixel(e.target.checked)} />
                  像素图缩放（最近邻）
                </label>
                <label>
                  背景容差 · {tolerance}
                  <input
                    type="range"
                    min="0"
                    max="180"
                    value={tolerance}
                    onChange={(e) => setTolerance(+e.target.value)}
                  />
                </label>
                <label>
                  缩放比例 · {scale}%
                  <input
                    type="range"
                    min="10"
                    max="400"
                    step="5"
                    value={scale}
                    onChange={(e) => setScale(+e.target.value)}
                  />
                </label>
              </div>
              <label className="row">
                <input
                  type="checkbox"
                  checked={unpremultiply}
                  onChange={(e) => {
                    correctAlpha(e.target.checked)
                    setDirty(true)
                  }}
                />
                修复预乘透明度（PixelFX）
              </label>
              {unpremultiply && (
                <small>
                  仅用于颜色已乘透明度的特效，普通 PNG 请保持关闭。保留半透明发光时请关闭自动抠图。
                </small>
              )}
              <small>
                自动抠图按四角颜色移除相连背景，适合纯色底图。关闭抠图时，去白边仅处理白色与透明区域。
              </small>
              {origin && origin.count > 1 && trim && (
                <small className="error">裁白边将改变图集网格，处理后需重新设置行列数。</small>
              )}
            </>
          ) : (
            <>
              <div className="fields">
                <label>
                  列数
                  <input
                    type="number"
                    min="1"
                    max="128"
                    value={cols || ''}
                    onChange={(e) => changeGrid(+e.target.value, rows)}
                  />
                </label>
                <label>
                  行数
                  <input
                    type="number"
                    min="1"
                    max="128"
                    disabled={merge}
                    value={rows || ''}
                    onChange={(e) => changeGrid(cols, +e.target.value)}
                  />
                </label>
                <label>
                  有效帧数
                  <input
                    type="number"
                    min="1"
                    max={cols * rows}
                    disabled={merge}
                    value={count || ''}
                    onChange={(e) => {
                      setResult({ ...result, count: +e.target.value })
                      reset()
                    }}
                  />
                </label>
                <label>
                  帧率 FPS
                  <input
                    type="number"
                    min="1"
                    max="30"
                    value={fps || ''}
                    onChange={(e) => {
                      setTimes([])
                      setFps(Math.min(30, Math.max(1, +e.target.value)))
                    }}
                  />
                </label>
              </div>
              <small>
                {preview
                  ? '视频与 GIF 按上传时设置的帧率提取前 64 帧，不含音频。图片按网格从左到右、从上到下播放。'
                  : merge
                    ? '按选取顺序排列，自动居中并补齐透明区域。'
                    : '上传时自动检测等距网格，请核对行列数。切分包包含独立 PNG、原图和 atlas.json。'}
              </small>
              {preview && url && valid && (
                <div className="stack compact">
                  <label>
                    播放模式
                    <select
                      value={policy}
                      onChange={(e) => {
                        const p = e.target.value as Timing['policy']
                        setPolicy(p)
                        setFrame(0)
                        repeatGif(p === 'oneshot' ? 1 : 0)
                      }}
                    >
                      <option value="cycle">循环</option>
                      <option value="oneshot">单次 · 停在末帧</option>
                      <option value="pingpong">往返</option>
                    </select>
                  </label>
                  <details>
                    <summary>逐帧时长 · {order.reduce((sum, i) => sum + ms[i], 0)} ms</summary>
                    <small>修改帧率会重置时长。往返共用同一帧的设置。</small>
                    <div className="time-grid">
                      {ms.map((v, i) => (
                        <label key={i}>
                          第 {i + 1} 帧 (ms)
                          <input
                            type="number"
                            min="10"
                            max="10000"
                            value={v || ''}
                            onFocus={() => step(i)}
                            onChange={(e) => {
                              const next = [...ms]
                              next[i] = +e.target.value
                              setTimes(next)
                            }}
                          />
                        </label>
                      ))}
                    </div>
                    <button className="link" onClick={() => setTimes([])}>
                      恢复统一帧率
                    </button>
                  </details>
                  {ms.some((v) => !Number.isInteger(v) || v < 10 || v > 10000) && (
                    <small role="alert">每帧时长需为 10 至 10000 的整数毫秒。</small>
                  )}
                  <details>
                    <summary>GIF 设置 · {gifScale}×</summary>
                    <div className="time-grid">
                      <label>
                        像素倍率
                        <select value={gifScale} onChange={(e) => scaleGif(+e.target.value)}>
                          {[1, 2, 3, 4, 6, 8].map((x) => (
                            <option value={x} key={x}>
                              {x}×
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        播放次数
                        <input
                          type="number"
                          min={0}
                          max={100}
                          value={gifPlays}
                          onChange={(e) => repeatGif(+e.target.value)}
                        />
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          checked={!gifBackground}
                          onChange={(e) => bgGif(e.target.checked ? '' : '#323640')}
                        />{' '}
                        透明背景
                      </label>
                      {gifBackground && (
                        <input
                          aria-label="GIF 背景色"
                          type="color"
                          value={gifBackground}
                          onChange={(e) => bgGif(e.target.value)}
                        />
                      )}
                    </div>
                    <small>次数包含首次播放，0 表示无限循环。GIF 按累计时间取整到 10 毫秒。</small>
                  </details>
                </div>
              )}
              {url && !dirty && (
                <small>
                  {valid
                    ? '单帧 ' +
                      fw +
                      ' × ' +
                      fh +
                      ' px' +
                      (dims[0] % cols || dims[1] % rows ? '，右侧或底部余数像素将被舍去。' : '')
                    : '请检查网格和有效帧数'}
                </small>
              )}
            </>
          )}
          {(process || merge) && (
            <button className="btn primary" disabled={busy || !url} onClick={apply}>
              <Sparkles />
              {process ? '应用处理' : '重新合图'}
            </button>
          )}
        </div>
        <div className="panel stack">
          <div className="row between">
            <h3>{process ? '实时处理' : dirty ? '原图预览' : preview ? '播放预览' : '画布预览'}</h3>
            {url && (
              <small>
                {dims[0]} × {dims[1]} px
              </small>
            )}
          </div>
          {process && dirty && (
            <small className={liveError ? 'error' : ''}>
              {liveError || (live ? '预览已更新，点击应用处理后可保存。' : original ? '正在更新预览…' : '')}
            </small>
          )}
          {url && !preview && !busy ? (
            <LiveView
              url={process && dirty ? live?.source || original : url}
              original={process ? original : undefined}
              cols={!process && valid ? cols : 1}
              rows={!process && valid ? rows : 1}
            />
          ) : (
            <div className="stage checked">
              {busy ? (
                <LoaderCircle className="spin" />
              ) : !url ? (
                <div className="empty">上传素材后在这里预览</div>
              ) : preview && valid ? (
                <SpritePreview url={url} fw={fw} fh={fh} cols={cols} frame={frame} />
              ) : (
                <small>请检查网格设置</small>
              )}
            </div>
          )}
          {url && preview && valid && (
            <div className="row controls">
              <button aria-label="上一帧" className="icon" onClick={() => step(frame - 1)}>
                <ChevronLeft />
              </button>
              <button
                aria-label={playing ? '暂停' : '播放'}
                className="icon"
                onClick={() => {
                  if (!playing && policy === 'oneshot' && frame === count - 1) setFrame(0)
                  setPlaying(!playing)
                }}
              >
                {playing ? <Pause /> : <Play />}
              </button>
              <button aria-label="下一帧" className="icon" onClick={() => step(frame + 1)}>
                <ChevronRight />
              </button>
              <input
                type="range"
                min={0}
                max={count - 1}
                value={frame}
                onChange={(e) => step(+e.target.value)}
              />
              <span>
                {frame + 1} / {count}
              </span>
            </div>
          )}
          {url && valid && !dirty && !busy && (
            <div className="row wrap">
              {origin && ctx.role !== 'viewer' && (
                <button className="btn primary" onClick={() => save(true)}>
                  <Save />
                  保存新版本
                </button>
              )}
              <button className={'btn ' + (!origin ? 'primary' : '')} onClick={() => save(false)}>
                另存为素材
              </button>
              {!process && (
                <button className="btn" onClick={() => output('zip')}>
                  {merge ? <Archive /> : <Scissors />}切图打包
                </button>
              )}
              {!process && (
                <button className="btn" onClick={() => output('engine')}>
                  <Archive />
                  导出 Godot / Aseprite
                </button>
              )}
              {preview ? (
                <button className="btn" onClick={() => output('gif')}>
                  <Download />
                  导出 GIF
                </button>
              ) : (
                <DownloadButton href={url} name={name + '.png'} />
              )}
            </div>
          )}
        </div>
      </div>
      {picker && <Picker ctx={ctx} close={() => setPicker(false)} onPick={load} />}
    </>
  )
}
