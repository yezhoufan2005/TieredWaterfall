import { expect, test } from '@playwright/test'

test('报告列表支持筛选、多选与批量导出 ZIP', async ({ page, request }) => {
  const suffix = Date.now()
  const prefix = `批量导出报告${suffix}`
  const createdTask = await request.post('/api/tasks', {
    data: {
      name: `批量导出字段任务 ${suffix}`,
      demo: true,
      fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }],
    },
  })
  const task = await createdTask.json()
  for (const title of [`${prefix}甲`, `${prefix}乙`]) {
    const created = await request.post('/api/reports', {
      data: {
        name: title,
        taskId: task.id,
        metadata: { title, reportType: '年度水资源公报', sharingScope: '内部使用', releaseForm: '原始明细' },
        demo: false,
        tendencies: false,
      },
    })
    expect(created.status()).toBe(201)
  }
  await page.goto('/reports')
  await expect(page.getByRole('heading', { name: '报告任务', exact: true })).toBeVisible()
  await page.getByLabel('搜索报告').fill(prefix)
  await expect(page.getByRole('table', { name: '报告列表' })).toContainText(`${prefix}甲`)
  await expect(page.getByRole('table', { name: '报告列表' })).toContainText(`${prefix}乙`)
  await page.getByLabel('选择全部报告').check()
  await expect(page.getByRole('button', { name: /导出报告（2）/ })).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: /导出报告（2）/ }).click()
  const file = await download
  expect(file.suggestedFilename()).toBe('reports-2.zip')
  expect(await file.failure()).toBeNull()

  await page.getByLabel('搜索报告').fill('没有这份报告')
  await expect(page.getByText('没有匹配的报告')).toBeVisible()
  await page.getByRole('button', { name: '清除筛选' }).click()
  await expect(page.getByRole('table', { name: '报告列表' })).toContainText(`${prefix}甲`)
})

test('标准与规则中心可查看报告规则和版本差异，模型与评估中心展示评估摘要', async ({ page, request }) => {
  const task = await request.post('/api/tasks', {
    data: { name: `规则差异字段任务 ${Date.now()}`, demo: true, fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }] },
  })
  const fieldTask = await task.json()
  const report = await request.post('/api/reports', {
    data: {
      name: `规则差异报告 ${Date.now()}`,
      taskId: fieldTask.id,
      metadata: { title: '规则差异报告', reportType: '年度水资源公报', sharingScope: '内部使用', releaseForm: '原始明细' },
      demo: false,
      tendencies: false,
    },
  })
  expect(report.status()).toBe(201)

  await page.goto('/rules')
  await expect(page.getByRole('heading', { name: '标准与规则', exact: true })).toBeVisible()
  await page.getByText('报告规则', { exact: true }).click()
  await expect(page.getByText('批准新规则')).toBeVisible()
  await page.getByText('版本与差异', { exact: true }).click()
  await expect(page.getByLabel('选择报告')).toBeVisible()
  await expect(page.getByText(/冻结规则版本/)).toBeVisible()

  await page.route('**/api/evaluation', route => route.fulfill({
    json: {
      available: true,
      latest: {
        time: '2026-12-28T14:34:16+00:00',
        benchmark: { cases: 11, metrics: { all: { hit: 11, total: 11 } }, ablations: { full: { all: { hit: 11, total: 11 } } } },
        manual: { available: true, summary: { checked: 5, agree: 4 } },
      },
      runs: [{ time: '2026-12-28T14:34:16+00:00', benchmark: { cases: 11, metrics: { all: { hit: 11, total: 11 } } } }],
    },
  }))
  await page.goto('/model')
  await expect(page.getByRole('heading', { name: '模型与评估', exact: true })).toBeVisible()
  await page.getByText('评估摘要', { exact: true }).click()
  await expect(page).toHaveURL(/\/model\/evaluation$/)
  await expect(page.getByRole('heading', { name: '本地评估摘要' })).toBeVisible()
  await expect(page.getByText('11/11（100%）').first()).toBeVisible()
  await page.goto('/')
  await expect(page.getByRole('region', { name: '最近评估摘要' })).toContainText('11/11（100%）')
})
