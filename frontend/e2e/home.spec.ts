import { expect, test } from '@playwright/test'

test('首页展示最近任务与待处理事项，旧查询参数链接重定向到稳定路由', async ({ page, request }) => {
  const created = await request.post('/api/tasks', {
    data: {
      name: '首页回归任务',
      demo: true,
      fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }],
    },
  })
  expect(created.status()).toBe(201)
  const task = await created.json()
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', exact: true })).toBeVisible()
  await expect(page.getByRole('complementary', { name: '主导航' })).toContainText('标准与规则')
  await expect(page.getByRole('region', { name: '快捷入口' })).toContainText('导入字段清单')
  await expect(page.getByRole('region', { name: '最近字段任务' })).toContainText('首页回归任务')
  await page.getByRole('button', { name: /首页回归任务/ }).click()
  await expect(page).toHaveURL(new RegExp(`/fields/${task.id}`))
  await expect(page.getByRole('complementary', { name: '字段详情' })).toBeVisible()

  await page.goto(`/?task=${task.id}`)
  await expect(page).toHaveURL(new RegExp(`/fields/${task.id}`))
  await page.goto(`/?task=${task.id}&view=reports`)
  await expect(page).toHaveURL(new RegExp(`/reports\\?task=${task.id}`))
  await expect(page.getByRole('heading', { name: '报告工作台', exact: true })).toBeVisible()
})

test('导航可到达规则、模型与评估、任务历史', async ({ page }) => {
  await page.goto('/')
  const nav = page.getByRole('complementary', { name: '主导航' })
  await nav.getByRole('link', { name: '标准与规则' }).click()
  await expect(page).toHaveURL(/\/rules$/)
  await expect(page.getByRole('heading', { name: '标准与规则', exact: true })).toBeVisible()
  await expect(page.getByText('规则候选', { exact: true })).toBeVisible()
  await nav.getByRole('link', { name: '模型与评估' }).click()
  await expect(page).toHaveURL(/\/model$/)
  await expect(page.getByRole('heading', { name: '模型与评估', exact: true })).toBeVisible()
  await nav.getByRole('link', { name: '任务历史' }).click()
  await expect(page).toHaveURL(/\/history$/)
  await expect(page.getByRole('heading', { name: '任务历史', exact: true })).toBeVisible()
  await nav.getByRole('link', { name: '演示模式' }).click()
  await expect(page).toHaveURL(/\/demo$/)
  await expect(page.getByRole('heading', { name: '演示模式', exact: true })).toBeVisible()
})

test('功能开关关闭时隐藏对应入口但仍可访问已有数据', async ({ page }) => {
  await page.route('**/api/features', route => route.fulfill({
    json: {
      batchProcessing: false, evaluationCenter: false, reportBatchCreate: false,
      advancedAnalytics: false, darkMode: false, commandPalette: false, demoMode: false,
    },
  }))
  await page.goto('/')
  const nav = page.getByRole('complementary', { name: '主导航' })
  await expect(nav.getByRole('link', { name: '标准与规则' })).toBeVisible()
  await expect(nav.getByRole('link', { name: '模型与评估' })).toHaveCount(0)
  await expect(nav.getByRole('link', { name: '演示模式' })).toHaveCount(0)
  await page.goto('/demo')
  await expect(page.getByText('演示模式已通过功能开关关闭')).toBeVisible()
  await page.goto('/model')
  await expect(page.getByRole('heading', { name: '模型与评估', exact: true })).toBeVisible()
})

test('命令面板开关开启时可用快捷键跳转页面和任务', async ({ page, request }) => {
  await page.route('**/api/features', route => route.fulfill({
    json: {
      batchProcessing: true, evaluationCenter: true, reportBatchCreate: false,
      advancedAnalytics: false, darkMode: false, commandPalette: true, demoMode: true,
    },
  }))
  const name = `命令面板任务 ${Date.now()}`
  const created = await request.post('/api/tasks', {
    data: { name, demo: true, fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }] },
  })
  const task = await created.json()
  await page.goto('/')
  await page.getByRole('button', { name: /命令 ⌘K/ }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('搜索页面、任务或报告').fill(name)
  await dialog.getByRole('button', { name: new RegExp(name) }).click()
  await expect(page).toHaveURL(new RegExp(`/fields/${task.id}`))
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /命令 ⌘K/ })).toBeVisible()
  await page.keyboard.press('Control+k')
  await expect(page.getByRole('dialog')).toBeVisible()
})
