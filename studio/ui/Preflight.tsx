import { dataURL, source, type Asset } from './core'
import { useEffect, useRef, useState } from 'react'
import { CircleAlert, CircleCheck } from 'lucide-react'

// A delayed library fetch must never overwrite a newer selection.
export function useUpload() {
  const [issue, setIssue] = useState('')
  const seq = useRef(0)
  function cancel() {
    seq.current++
    setIssue('')
  }
  async function read(file: Asset | File | undefined, accept: (data: string) => void, video = false) {
    const ticket = ++seq.current
    setIssue('正在读取文件…')
    try {
      if (!file) throw Error('原素材已不可用，请重新选择。')
      if (file instanceof File) {
        if (video && !['video/mp4', 'video/webm', 'video/quicktime', 'image/gif'].includes(file.type))
          throw Error('请上传 MP4、MOV、WebM 或 GIF。')
        if (!video && !['image/png', 'image/jpeg', 'image/webp'].includes(file.type))
          throw Error('请上传 PNG、JPG 或 WebP 图片。')
      }
      const data = file instanceof File ? await dataURL(file) : await source(file)
      if (ticket !== seq.current) return
      accept(data)
      setIssue('')
    } catch (e) {
      if (ticket === seq.current) setIssue(friendly(e))
    }
  }
  return { issue, read, cancel }
}

export function useDimensions(src: string) {
  const [info, set] = useState({ src: '', width: 0, height: 0, error: '' })
  useEffect(() => {
    if (!src) return
    const img = new Image()
    img.onload = () => {
      const { naturalWidth: width, naturalHeight: height } = img
      const error =
        width * height > 16777216 || Math.max(width, height) > 16384
          ? '请先缩小图片，画布上限为 16777216 像素，最长边为 16384 像素。'
          : ''
      set({ src, width, height, error })
    }
    img.onerror = () =>
      set({ src, width: 0, height: 0, error: '图片无法读取，请重新选择 PNG、JPG 或 WebP 文件。' })
    img.src = src
    return () => {
      img.onload = img.onerror = null
    }
  }, [src])
  return !src
    ? { width: 0, height: 0, error: '' }
    : info.src === src
      ? info
      : { width: 0, height: 0, error: '正在检查图片…' }
}

export function mapIssue(grid: string, cols: number) {
  const start = grid.indexOf('s'),
    end = grid.indexOf('e')
  if (start < 0 || end < 0) return '请标出地图起点和终点。'
  const reachable = new Set([start])
  for (const i of reachable) {
    if (i === end) return ''
    for (const next of [i - cols, i + cols, i - 1, i + 1]) {
      if (
        next < 0 ||
        next >= grid.length ||
        Math.abs((i % cols) - (next % cols)) > 1 ||
        'bwx'.includes(grid[next])
      )
        continue
      reachable.add(next)
    }
  }
  return '起点和终点之间没有通路，请移除部分障碍或水域。'
}
export function friendly(e: unknown) {
  const msg = e instanceof Error ? e.message : String(e)
  if (/fetch|network|load failed/i.test(msg))
    return '连接中断，请先到任务队列确认是否已提交，再决定是否重试。'
  if (/timeout|timed out/i.test(msg)) return '等待超时，请先查看任务队列，避免重复提交。'
  return msg
}
export function Preflight({ issue, error, output }: { issue: string; error: string; output: string }) {
  return (
    <div className="preflight">
      <strong>{output}</strong>
      <div aria-live="polite" className={issue ? 'check-issue' : 'check-ready'}>
        {issue ? <CircleAlert /> : <CircleCheck />}
        {issue || '已通过表单检查'}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
