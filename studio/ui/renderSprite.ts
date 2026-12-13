// Pixi's CSP polyfills keep runtime code generation disabled.
import 'pixi.js/unsafe-eval'
import { Application, Rectangle, Sprite, Texture, ImageSource } from 'pixi.js'

export async function mount(image: HTMLImageElement, w: number, h: number, cols: number) {
  const app = new Application()
  const ratio = Math.min(1, 1024 / Math.max(w, h))
  await app.init({
    width: Math.max(1, Math.round(w * ratio)),
    height: Math.max(1, Math.round(h * ratio)),
    preference: 'canvas',
    backgroundAlpha: 0,
    autoStart: false,
  })
  const source = new ImageSource({ resource: image, scaleMode: 'nearest' })
  const texture = new Texture({ source, frame: new Rectangle(0, 0, w, h), dynamic: true })
  const sprite = new Sprite(texture)
  sprite.anchor.set(0.5)
  sprite.position.set(app.screen.width / 2, app.screen.height / 2)
  app.stage.addChild(sprite)
  const canvas = app.canvas as HTMLCanvasElement
  canvas.setAttribute('aria-label', 'PixiJS 动画预览')
  return {
    canvas,
    draw({ frame, zoom, flip }: { frame: number; zoom: number; flip: boolean }) {
      texture.frame.x = (frame % cols) * w
      texture.frame.y = Math.floor(frame / cols) * h
      texture.update()
      sprite.scale.set((flip ? -1 : 1) * zoom * ratio, zoom * ratio)
      app.render()
    },
    destroy() {
      app.destroy(true, { children: true, texture: true, textureSource: true })
    },
  }
}
