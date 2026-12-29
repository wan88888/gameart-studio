import { test, expect } from '@playwright/test'

test('工作台、创作入口及参考图', async ({ page }) => {
  await page.goto('/')
  await expect(page.locator('.creator')).toHaveCount(6)
  await expect(page.locator('.tools button')).toHaveCount(3)
  await page.getByText('开始创作').click()
  await page.locator('dialog').getByText('角色生成').click()
  await page.getByText('填入示例').click()
  await expect(page.locator('textarea')).toHaveValue(/精灵/)
  await page.getByText('从素材库选择').click()
  await page.locator('dialog .asset').first().locator('.cover').click()
  await expect(page.locator('.upload img')).toBeVisible()
  await page.locator('nav').getByText('批量生成').click()
  await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(6)
})

test('搜索、收藏和保存版本', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('搜索素材').fill('生命药水')
  await expect(page.locator('.asset')).toHaveCount(1)
  await page.getByRole('button', { name: '收藏', exact: true }).click()
  await expect(page.locator('.heart.liked')).toBeVisible()
  await page.locator('.cover').click()
  await page.locator('dialog').getByText('图片后处理').click()
  await page.getByText('应用处理').click()
  await page.getByText('保存新版本').click()
  await expect(page).toHaveURL(/#library$/)
  await page.reload()
  await page.getByText('我的收藏').click()
  await page.locator('.cover').first().click()
  await expect(page.locator('dialog select option')).toHaveCount(2)
  await page.locator('dialog select').selectOption({ index: 1 })
  await expect(page.locator('dialog')).toContainText('示例素材')
})

test('图集网格与动画导出', async ({ page }) => {
  await page.goto('/#sheet')
  await page.locator('input[type=file]').setInputFiles('src/kingdomrush-hud-icons.png')
  await expect(page.getByLabel('列数')).toHaveValue('5')
  const zip = page.waitForEvent('download')
  await page.getByText('切图打包').click()
  expect((await zip).suggestedFilename()).toMatch(/\.zip$/)
  await page.getByText('合并图片').click()
  await page
    .locator('input[type=file]')
    .setInputFiles(['studio/public/art/character.webp', 'studio/public/art/item.webp'])
  await expect(page.getByLabel('有效帧数')).toHaveValue('2')
  await page.locator('nav').getByText('动画预览').click()
  await page.getByText('使用示例素材').click()
  await page.getByLabel('暂停').click()
  await expect(page.locator('canvas[aria-label="PixiJS 动画预览"]')).toBeVisible()
  await page.getByLabel('水平翻转').click()
  await page.getByLabel('预览缩放').selectOption('1.5')
  await expect(page.getByLabel('水平翻转')).toHaveAttribute('aria-pressed', 'true')
  await page.getByLabel('下一帧').click()
  await expect(page.locator('.controls')).toContainText('/ 6')
  const gif = page.waitForEvent('download')
  await page.getByText('导出 GIF').click()
  expect((await gif).suggestedFilename()).toMatch(/\.gif$/)
  const engine = page.waitForEvent('download')
  await page.getByText('导出 Godot / Aseprite').click()
  expect((await engine).suggestedFilename()).toMatch(/-engine\.zip$/)
  await page.locator('input[type=file]').setInputFiles('src/video2dsprite-ryo/run-6s.mp4')
  await expect(page.getByLabel('有效帧数')).toHaveValue('36')
})

test('窄屏无横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/')
  await expect(page.locator('aside')).not.toBeVisible()
  for (const route of [
    'home',
    'library',
    'queue',
    'character',
    'animation',
    'item',
    'scene',
    'effect',
    'ui',
    'sheet',
    'preview',
    'process',
    'batch',
    'models',
    'templates',
    'flows',
    'spreadsheet',
    'review',
    'stage',
    'atelier',
    'playmix',
  ]) {
    await page.goto('/#' + route)
    await page.waitForTimeout(150)
    expect(await page.evaluate(() => document.documentElement.scrollWidth), route).toBeLessThanOrEqual(375)
  }
})

test('模型选择、禁用校验与配置持久化', async ({ page, request }) => {
  await page.goto('/#models')
  await expect(page.getByLabel('图片模型')).toHaveValue('codex-image_gen')
  await expect(page.getByLabel('视频模型')).toHaveValue('sprite')
  expect(await page.locator('select').nth(1).locator('option:disabled').count()).toBeGreaterThan(1)
  const result = await request.post('/api/preferences', {
    data: { imageModel: 'codex-image_gen', videoModel: 'unauthorized' },
  })
  expect(result.status()).toBe(400)
  await page.getByLabel('默认特效方式').selectOption('fx')
  await page.getByText('保存设置').click()
  await expect(page.getByRole('status')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('默认特效方式')).toHaveValue('fx')
  await page.locator('nav').getByText('特效生成').click()
  await expect(page.getByLabel('特效方式')).toHaveValue('fx')
  await page.getByLabel('素材类型').selectOption('魔法特效')
  await page.getByText('开始生成').click()
  await expect(page.getByText('查看素材').first()).toBeVisible({ timeout: 20000 })
  await page.getByText('查看素材').first().click()
  await expect(page.locator('dialog')).toContainText('12 帧')
  await page.getByText('生产记录与审核').click()
  await expect(page.locator('dialog')).toContainText('fx_build.py')
  await page.getByPlaceholder('填写审核意见（可选）').fill('已复核粒子效果')
  await page.getByText('确认采用').click()
  await expect(page.locator('dialog summary').first()).toContainText('已确认')
  const download = page.waitForEvent('download')
  await page.locator('dialog').getByRole('button', { name: '资源包', exact: true }).click()
  expect((await download).suggestedFilename()).toMatch(/zip$/)
})

test('编辑底图并验证地图在浏览器里的路线', async ({ page }) => {
  await page.goto('/#scene')
  await page.getByLabel('场景类型').selectOption('俯视地图')
  await page.getByText('使用已有底图').click()
  await page.locator('input[type=file]').setInputFiles('src/forest-shrine-base.png')
  await page.getByText('水域', { exact: true }).click()
  await page.locator('.board button').nth(75).click()
  await expect(page.locator('.board button').nth(75)).toHaveClass(/tile w/)
  await page.getByText('构建地图资源').click()
  const play = page.getByText('试玩地图').first()
  await expect(play).toBeVisible({ timeout: 20000 })
  const popup = page.waitForEvent('popup')
  await play.click()
  const preview = await popup
  await preview.waitForFunction(() => window['__scene']?.ready, null, { timeout: 6500 })
  const routes = await preview.evaluate(() => window['__scene'].traverseAll())
  expect(routes.ok).toBeTruthy()
  expect(routes.results.length).toBeGreaterThan(0)
  expect(routes.results.every((r) => r.ok)).toBeTruthy()
})

test('批量生成提交同批角色、地图和多个动作', async ({ page }) => {
  await page.goto('/#batch')
  await page.getByText('填入示例').click()
  await page.getByRole('button', { name: '奔跑', exact: true }).click()
  const payload = page.waitForRequest((r) => r.url().endsWith('/api/generate'))
  // Inspect the real UI payload without starting provider work.
  await page.route('**/api/generate', (r) => r.fulfill({ json: { ids: [] } }))
  await page.getByRole('button', { name: '批量生成 · 7' }).click()
  const data = (await payload).postDataJSON()
  expect(data.items.filter((i) => i.kind === 'animation').map((i) => i.action)).toEqual(['待机', '奔跑'])
  expect(data.items.find((i) => i.kind === 'scene').cells).toHaveLength(384)
  expect(data.items.find((i) => i.kind === 'character')).toBeTruthy()
})

test('项目切换、移入回收站及恢复版本', async ({ page }) => {
  await page.goto('/#library')
  await page.getByLabel('搜索素材').fill('冰晶幼龙')
  const name = await page.locator('.caption strong').first().innerText()
  await page.locator('.cover').first().click()
  page.once('dialog', (d) => d.accept())
  await page.getByText('移入回收站', { exact: true }).click()
  await expect(page.locator('.caption strong').getByText(name, { exact: true })).toHaveCount(0)
  await page.getByLabel('工作区管理').click()
  await page.getByText('回收站', { exact: true }).click()
  await expect(page.locator('dialog')).toContainText(name)
  await page.getByRole('button', { name: '恢复', exact: true }).click()
  await expect(page.locator('dialog')).toContainText('回收站为空')
  await page.getByText('项目', { exact: true }).click()
  await page.getByLabel('新项目名称').fill('测试岛')
  await page.getByRole('button', { name: '新建项目' }).click()
  await expect(page.locator('.project-name')).toHaveText('测试岛')
  await page.locator('nav').getByText('素材库').click()
  await expect(page.locator('.asset')).toHaveCount(0)
  await page.getByLabel('工作区管理').click()
  await page.getByLabel('当前项目').selectOption('default')
  await expect(page.locator('.project-name')).toHaveText('默认项目')
})

test('离线 API 文档可展开生成请求', async ({ page }) => {
  const remote: string[] = []
  page.on('request', (req) => {
    if (!req.url().startsWith('http://127.0.0.1:18765/')) remote.push(req.url())
  })
  await page.goto('/docs')
  const endpoint = page.locator('.opblock-summary').filter({ hasText: '/api/generate' })
  await endpoint.click()
  await expect(page.getByText(/提交 1 至 100 个素材任务/)).toBeVisible()
  expect(remote).toEqual([])
})

test('配置付费服务，切换视频模型并逐次确认', async ({ page }) => {
  await page.goto('/#models')
  const key = 'studio-offline-test-fixture'
  await page.getByRole('combobox', { name: '服务商', exact: true }).selectOption('xai')
  await page.getByLabel('API Key', { exact: true }).fill(key)
  await page.getByLabel('剩余可调用次数').fill('3')
  await page.getByText('保存 API 配置', { exact: true }).click()
  await expect(page.getByText('移除密钥', { exact: true })).toBeVisible()
  await expect(page.getByLabel('API Key', { exact: true })).toHaveValue('')
  await expect(page.getByRole('combobox', { name: '图片模型', exact: true })).toHaveValue('codex-image_gen')
  const model = 'xai/grok-imagine-video-1.5'
  await page.getByRole('combobox', { name: '视频模型', exact: true }).selectOption(model)
  await page.getByText('保存设置', { exact: true }).click()
  await expect(page.getByRole('status')).toContainText('已保存')
  await page.locator('nav').getByText('动画生成').click()
  await expect(page.getByLabel('本次动作生成方式')).toHaveValue(model)
  await page.locator('input[type=file]').setInputFiles('src/v040/aria-master.png')
  await expect(page.locator('.upload img')).toBeVisible()
  const sent: unknown[] = []
  await page.route('**/api/generate', (route) => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ json: { ids: [] } })
  })
  page.once('dialog', (dialog) => dialog.dismiss())
  await page.getByText('开始生成', { exact: true }).click()
  expect(sent.length).toBe(0)
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByText('开始生成', { exact: true }).click()
  await expect(page).toHaveURL(/#queue$/)
  expect(sent[0]).toMatchObject({ paidModels: [model], items: [{ kind: 'animation', videoModel: model }] })
  expect(JSON.stringify(sent)).not.toContain(key)
  await page.locator('footer').getByText('模型管理').click()
  await page.getByRole('combobox', { name: '视频模型', exact: true }).selectOption('sprite')
  await page.getByText('保存设置', { exact: true }).click()
  await expect(page.getByRole('status')).toContainText('已保存')
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByText('移除密钥', { exact: true }).click()
  await expect(page.getByText('移除密钥', { exact: true })).toHaveCount(0)
})

test('保存项目色板与提示词，复用到创作表单', async ({ page }) => {
  await page.goto('/#templates')
  await page.getByLabel('名称', { exact: true }).fill('黄昏')
  await page.getByLabel('画风说明').fill('水彩，柔和光照')
  await page.getByText('加入色板').click()
  await page.getByText('保存风格模板').click()
  await expect(page.getByText('黄昏 · v1')).toBeVisible()
  await page.getByRole('button', { name: '提示词', exact: true }).click()
  await page.getByLabel('名称', { exact: true }).fill('小图标')
  await page.getByLabel('提示词内容').fill('无描边 {描述}')
  await page.getByText('保存提示词').click()
  await page.getByText('用于生成').click()
  await expect(page.getByRole('combobox', { name: '提示词', exact: true })).not.toHaveValue('')
  await page.getByRole('combobox', { name: '风格模板', exact: true }).selectOption({ label: '黄昏 · v1' })
  await expect(page.locator('.swatch')).toHaveCount(1)
})

test('表格预检、导出工作流和图层保存', async ({ page, request }) => {
  await page.goto('/#spreadsheet')
  const template = await request.get('/api/batch-template')
  await page.locator('input[type=file]').setInputFiles({
    name: '任务.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: await template.body(),
  })
  await expect(page.getByRole('button', { name: '提交 5 个任务' })).toBeVisible()
  await page.locator('nav').getByText('工作流编辑器').click()
  await page.getByLabel('名称', { exact: true }).fill('逐帧导出')
  await page.getByText('＋ 缩放').click()
  await page.getByText('保存工作流').click()
  await page.getByLabel('试运行素材').selectOption({ index: 1 })
  const download = page.waitForEvent('download')
  await page.getByText('执行并下载').click()
  expect((await download).suggestedFilename()).toMatch(/zip$/)
  await page.locator('nav').getByText('组合预览').click()
  await page.getByLabel('添加图层').selectOption({ index: 1 })
  await page.getByLabel('添加图层').selectOption({ index: 2 })
  await page.getByLabel('组合名称').fill('试景')
  await page.getByText('保存组合').click()
  await expect(page.getByLabel('打开组合')).not.toHaveValue('')
  await page.reload()
  await page.getByLabel('打开组合').selectOption({ index: 1 })
  await expect(page.locator('.stage-layer')).toHaveCount(2)
  const shot = page.waitForEvent('download')
  await page.getByText('导出当前画面').click()
  expect((await shot).suggestedFilename()).toMatch(/png$/)
})

test('审核分配、批注与项目专用凭据', async ({ page }) => {
  await page.goto('/#review')
  await page.locator('.desk-entry').filter({ hasText: '秘藏宝箱' }).first().click()
  await page.locator('dialog summary').first().click()
  await page.getByPlaceholder('选择成员').fill('本机工作区')
  await page.getByText('提交审核', { exact: true }).click()
  await expect(page.locator('.review-event')).toHaveCount(1)
  await page.getByPlaceholder('填写审核意见（可选）').fill('检查阴影')
  await page.getByRole('button', { name: '添加批注' }).click()
  await expect(page.locator('.review-event')).toHaveCount(2)
  await page.keyboard.press('Escape')
  await page.getByLabel('待我审核').check()
  await expect(page.locator('.desk-entry')).toHaveCount(1)
  await page.locator('nav').getByText('PlayMix').click()
  await page.getByText('启用同步凭据').click()
  await expect(page.getByLabel('PLAYMIX_TOKEN', { exact: true })).not.toHaveValue('')
  await page.reload()
  await expect(page.getByText('轮换凭据')).toBeVisible()
  await expect(page.getByLabel('PLAYMIX_TOKEN', { exact: true })).toHaveCount(0)
  page.once('dialog', (d) => d.accept())
  await page.getByText('撤销凭据').click()
  await expect(page.getByText('启用同步凭据')).toBeVisible()
})

test('精灵工坊 · 本地旋转、交互预览、像素修补与窄屏', async ({ page }) => {
  await page.goto('/#atelier')
  await page.getByRole('button', { name: '旋转道具', exact: true }).click()
  await page.getByLabel('造型').selectOption('bottle')
  await page.getByLabel('旋转角度数').selectOption('8')
  await page.getByRole('button', { name: '开始制作' }).click()
  const article = page.locator('.forge-order article').first()
  await expect(article).toContainText('已完成', { timeout: 20000 })
  const [preview] = await Promise.all([
    page.context().waitForEvent('page'),
    article.getByText('旋转与破碎').click(),
  ])
  await preview.waitForLoadState()
  await expect(preview.locator('canvas').first()).toBeVisible()
  await preview.close()
  await page.getByRole('button', { name: '像素修补' }).click()
  await page.locator('main input[type=file]').setInputFiles('studio/public/art/forge/chest.webp')
  const canvas = page.getByLabel('像素画布')
  await expect(canvas).toBeVisible()
  await canvas.click({ position: { x: 50, y: 50 } })
  await expect(page.getByText('1 / 1024')).toBeVisible()
  await page.getByRole('button', { name: '开始制作' }).click()
  await expect(article).toContainText('已完成', { timeout: 10000 })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.body.scrollWidth <= window.innerWidth)).toBe(true)
})

test('精灵工坊 · 八方向动画直接带入地图试玩', async ({ page }) => {
  test.setTimeout(60000)
  await page.goto('/#atelier')
  await expect(page.locator('.forge-tools button')).toHaveCount(12)
  await page.getByRole('button', { name: '开始制作' }).click()
  const article = page.locator('.forge-order article').first()
  await expect(article).toContainText('已完成', { timeout: 25000 })
  await article.getByText('放入地图试玩').click()
  await expect(page.getByLabel('八方向角色')).not.toHaveValue('')
  await page.locator('main input[type=file]').setInputFiles('studio/public/art/scene.webp')
  await page.locator('.trial-grid button').nth(5).click()
  await page.getByRole('button', { name: '开始制作' }).click()
  await expect(article).toContainText('已完成', { timeout: 25000 })
  const [preview] = await Promise.all([
    page.context().waitForEvent('page'),
    article.getByText('试玩地图').click(),
  ])
  await preview.waitForLoadState()
  await expect(preview.locator('canvas').first()).toBeVisible()
  await expect(preview.locator('#loading')).toHaveCount(0, { timeout: 10000 })
  const start = await preview.evaluate<number>('World.hero.x')
  await preview.keyboard.down('ArrowRight')
  await expect.poll(() => preview.evaluate<number>('World.hero.x')).toBeGreaterThan(start)
  await preview.keyboard.up('ArrowRight')
  await preview.close()
})
