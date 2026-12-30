import { expect, test } from '@playwright/test'

test('报告工作台创建、上下文提级、复核、字段变化联动与导出', async ({ page, request }) => {
  const created = await request.post('/api/tasks', {
    data: {
      name: '报告字段任务',
      demo: true,
      fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }],
    },
  })
  expect(created.status()).toBe(201)
  const { id } = await created.json()
  await page.goto(`/?task=${id}&view=reports`)
  const detail = page.getByRole('complementary', { name: '报告详情' })
  await page.getByRole('button', { name: '新建报告任务' }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('报告标题').fill('2024年示例水资源公报')
  await dialog.getByLabel('报告类型', { exact: true }).fill('年度水资源公报')
  await dialog.getByRole('button', { name: '新建报告任务' }).click()
  await expect(detail).toContainText('报告级结论')
  await expect(detail).toContainText('3 级')
  await expect(detail).toContainText('一般数据')

  await detail.getByRole('button', { name: '调整上下文' }).click()
  const contextDialog = page.getByRole('dialog')
  await contextDialog.getByRole('button', { name: '添加' }).first().click()
  await contextDialog.locator('.context-row:not(.scene-row):not(.association-row) input.ant-input').first().fill('多个业务部门')
  await contextDialog.locator('.scene-row input.ant-input').first().fill('全国水文测站数据')
  await contextDialog.locator('.scene-row input.ant-input').nth(1).fill('报告说明第 3 节')
  await contextDialog.getByRole('button', { name: '保存并重推' }).click()
  await expect(detail).toContainText('4 级')
  await expect(detail).toContainText('重要数据')
  await expect(detail).toContainText('R2 · 组合放大')
  await expect(detail).toContainText('场景 · 覆盖度：全国水文测站数据')

  const source = page.getByRole('complementary', { name: '报告原文' })
  await source.locator('input[type=file]').setInputFiles({
    name: 'report-manifest.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({
      sections: [{ heading: '1 综述', level: 1, page: 2, text: '全年供水量 120 亿立方米' }],
      tables: [{ caption: '表 1 供水量', page: 2, headers: ['指标', '数值'], rows: [['供水量', '120']] }],
    })),
  })
  await expect(source).toContainText('report-manifest.json · JSON · 已解析')
  await source.getByText('章节片段 1 个').click()
  await expect(source).toContainText('1 综述')
  await expect(source).toContainText('第 2 页')
  await source.getByText('表格 1 张').click()
  await expect(source).toContainText('表 1 供水量')

  await page.getByRole('button', { name: '模型辅助' }).click()
  const assistDialog = page.getByRole('dialog')
  await expect(assistDialog).toContainText('报告模型辅助')
  await expect(assistDialog).toContainText(/提示版本 report-assist-v1|未配置模型服务/)
  await assistDialog.getByText('当前外发模式将发送的报告证据').click()
  await expect(assistDialog).toContainText('[D1]')
  await expect(assistDialog).toContainText('全年供水量 120 亿立方米')
  await assistDialog.getByText('回看已存报告调用记录').click()
  await expect(assistDialog).toContainText(/没有该报告的模型调用记录|测试调用|token/)
  await assistDialog.getByRole('button', { name: 'Close' }).click()

  await source.getByRole('button', { name: '人工复核' }).click()
  const reviewDialog = page.getByRole('dialog')
  await reviewDialog.getByLabel('复核人').fill('E2E')
  await reviewDialog.getByRole('textbox', { name: /复核依据/ }).fill('报告上下文与域一致')
  await reviewDialog.getByRole('button', { name: '保存复核' }).click()
  await expect(detail).toContainText('已复核')
  await page.reload()
  await expect(detail).toContainText('已复核')

  const changed = await request.post(`/api/tasks/${id}/rows/2/reviews`, {
    data: { version: 0, term: '测站名称', reason: '字段复核更新', choice: 0 },
  })
  expect(changed.status()).toBe(200)
  await page.reload()
  await expect(detail).toContainText('报告字段或上下文已更新')
  await expect(detail).toContainText('待复核')

  await page.getByRole('button', { name: '导出报告' }).click()
  const exportDialog = page.getByRole('dialog')
  const download = page.waitForEvent('download')
  await exportDialog.getByRole('button', { name: '导出 XLSX' }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.xlsx$/)
  expect(await file.failure()).toBeNull()
})
