import { expect, test } from '@playwright/test'

// 报告列表删除、批量导出 ZIP 入口与后台解析状态流程
test('报告列表删除所选与批量导出 ZIP', async ({ page, request }) => {
  const suffix = String(Date.now())
  const task = await request.post('/api/tasks', {
    data: { name: `生命周期字段任务 ${suffix}`, demo: true, fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }] },
  })
  expect(task.status()).toBe(201)
  const { id: taskId } = await task.json()
  const created: number[] = []
  for (const name of [`${suffix} 待删除报告`, `${suffix} 保留报告`]) {
    const response = await request.post('/api/reports', {
      data: {
        name,
        taskId,
        metadata: { title: name, reportType: '年度水资源公报', sharingScope: '内部使用', releaseForm: '原始明细' },
        demo: false,
        tendencies: false,
      },
    })
    expect(response.status()).toBe(201)
    created.push((await response.json()).id)
  }
  const [removed, kept] = created

  await page.goto('/reports')
  await page.getByLabel('搜索报告').fill(suffix)
  await page.getByLabel(`选择报告 ${suffix} 待删除报告`).check()
  await page.getByRole('button', { name: '删除所选（1）' }).click()
  await page.locator('.ant-popover').getByRole('button', { name: /删\s*除/ }).click()
  await expect(page.getByRole('table', { name: '报告任务列表', exact: true })).not.toContainText(`${suffix} 待删除报告`)
  await expect(page.getByRole('table', { name: '报告任务列表', exact: true })).toContainText(`${suffix} 保留报告`)
  expect((await request.get(`/api/reports/${removed}`)).status()).toBe(404)

  // 批量导出接口：按所选编号打包 ZIP，保留的报告可导出
  const exported = await request.post('/api/reports/export', { data: { ids: [kept] } })
  expect(exported.status()).toBe(200)
  expect(exported.headers()['content-type']).toContain('application/zip')
  const missing = await request.post('/api/reports/export', { data: { ids: [removed] } })
  expect(missing.status()).toBe(404)
})

test('后台解析任务展示状态并在完成后刷新为已解析', async ({ page, request }) => {
  const suffix = String(Date.now())
  const task = await request.post('/api/tasks', {
    data: { name: `后台解析字段任务 ${suffix}`, demo: true, fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }] },
  })
  const { id: taskId } = await task.json()
  const report = await request.post('/api/reports', {
    data: {
      name: `后台解析报告 ${suffix}`,
      taskId,
      metadata: { title: `后台解析报告 ${suffix}`, reportType: '年度水资源公报', sharingScope: '内部使用', releaseForm: '原始明细' },
      demo: false,
      tendencies: false,
    },
  })
  expect(report.status()).toBe(201)
  const { id } = await report.json()

  await page.goto(`/reports/${id}`)
  const source = page.getByRole('complementary', { name: '报告原文' })
  const manifest = {
    sections: [{ heading: '1 综述', level: 1, page: 2, text: '全年供水量 120 亿立方米' }],
    tables: [{ caption: '表 1 供水量', page: 2, headers: ['指标', '数值'], rows: [['供水量', '120']] }],
  }
  await source.locator('input[type=file]').setInputFiles({
    name: 'background-manifest.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(manifest)),
  })
  await expect(source).toContainText('background-manifest.json')
  await expect(source).toContainText(/background-manifest\.json · JSON · 已解析/)
  await expect(source).toContainText('后台解析任务')
  await expect(source).toContainText('章节片段 1 个')
  await source.getByText('章节片段 1 个').click()
  await expect(source).toContainText('1 综述')
})
