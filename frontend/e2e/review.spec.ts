import { expect, test } from '@playwright/test'

test('新任务保持来源隔离，复核持久化，术语修改使旧级别失效', async ({ page }) => {
  await page.goto('/fields')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('导入字段').click()
  await page.locator('input[type=file]').setInputFiles({
    name: 'sample.csv', mimeType: 'text/csv',
    buffer: Buffer.from('表名,表描述,字段名,字段描述,分级\nDEMO_IRR,灌区信息,IRNM,灌区名称,5级'),
  })
  await expect(page.getByText('不参与判断：分级')).toBeVisible()
  await button('导入并核对').click()
  const detail = page.getByRole('complementary', {name: '字段详情'})
  await expect(detail).toContainText('术语未确认')
  await expect(detail).not.toContainText('合成规则')
  await page.goto('/fields')
  await button('使用样例').click()
  await button('导入并核对').click()
  const guide = page.getByRole('region', { name: '演示引导' })
  await expect(page).toHaveURL(/guide=0/)
  await expect(guide).toContainText('1 / 6')
  await expect(page.getByText(/目录 demo-v1/)).toBeVisible()
  await guide.getByRole('button', { name: '结束演示' }).click()
  await expect(guide).toHaveCount(0)
  await page.getByRole('button', {name: /IRNM.*DEMO_IRR/}).click()
  await expect(detail).toContainText('同一术语有多条规则')
  const taskUrl = page.url()
  await page.goto('/rules/catalog')
  await expect(page.getByRole('table', {name: '规则候选', exact: true}).locator('tbody tr').first()).toBeVisible()
  await page.getByLabel('检索目录').fill('水位')
  await expect(page.getByRole('table', {name: '规则候选', exact: true}).locator('tbody tr').first()).toBeVisible()
  await page.goto(taskUrl)
  await expect(detail).toContainText('同一术语有多条规则')
  await button('人工复核').click()
  await page.getByRole('radio').last().check()
  await page.locator('#reason').fill('取用水户')
  await button('确认复核').click()
  await expect(detail).toContainText('人工确认级别')
  await page.reload()
  await page.getByRole('button', {name: /IRNM.*DEMO_IRR/}).click()
  await expect(detail).toContainText('人工确认级别')
  await detail.locator('h4 button').click()
  await page.locator('#term').fill('新业务术语')
  await page.locator('#reason').fill('业务范围修正')
  await button('保存并重算').click()
  await expect(detail).toContainText('未覆盖该术语')
  await expect(page.locator('.grade-row')).toHaveCount(0)
  await button('导出字段').click()
  const exportDialog = page.getByRole('dialog')
  await exportDialog.getByRole('radio', { name: /XLSX/ }).check()
  const download = page.waitForEvent('download')
  await exportDialog.getByRole('button', { name: /导出 \d+ 条/ }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.xlsx$/)
  expect(await file.failure()).toBeNull()
})

test('大清单分页、跨页键盘移动、待复核原因筛选与历史任务', async ({ page, request }) => {
  // 合成 150 行：表级参考 ST_RIVER_R.Z 与未知表交替，不使用真实材料
  const fields = Array.from({ length: 150 }, (_, i) => ({
    id: i + 2, table: i % 2 ? 'UNKNOWN_E' : 'ST_RIVER_R', code: i % 2 ? `X${i}` : 'Z', tableNote: '', note: '',
  }))
  const created = await request.post('/api/tasks', { data: { name: '分页回归', fields } })
  expect(created.status()).toBe(201)
  const { id } = await created.json()
  await page.goto(`/?task=${id}`)
  const rows = page.locator('table.records tbody tr')
  await expect(rows).toHaveCount(100)
  await rows.nth(99).locator('button').click()
  await page.keyboard.press('ArrowDown')
  await expect(rows).toHaveCount(50)
  await expect(page.locator('#row-102 button')).toBeFocused()
  await expect(page.getByRole('complementary', {name: '字段详情'})).toContainText('101 / 150')
  await page.getByRole('button', { name: /^待复核/ }).click()
  await expect(page.getByRole('group', { name: '待复核原因' })).toContainText('仅标准参考75')
  await page.goto('/fields')
  await expect(page.getByRole('table', { name: '字段任务列表', exact: true })).toContainText(`#${id} 分页回归`)
})

test('使用样例自动进入字段演示引导，快捷键复核后保留筛选并转到下一条，刷新恢复位置', async ({ page }) => {
  await page.goto('/fields')
  await page.getByRole('button', { name: '使用样例', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '导入并核对' }).click()
  const guide = page.getByRole('region', { name: '演示引导' })
  const detail = page.getByRole('complementary', { name: '字段详情' })
  await expect(page).toHaveURL(/guide=0/)
  await expect(guide).toContainText('1 / 6')
  await expect(detail.locator('h3')).toHaveText('ST_SED_R.S')
  await guide.getByRole('button', { name: /下一步/ }).click()
  await expect(guide).toContainText('仅标准参考')
  await guide.getByRole('button', { name: /下一步/ }).click()
  await guide.getByRole('button', { name: /下一步/ }).click()
  await expect(detail.locator('h3')).toHaveText('DEMO_IRR.IRNM')
  await expect(guide).toContainText('有 2 条候选')
  await guide.getByRole('button', { name: '结束演示' }).click()
  await expect(guide).toHaveCount(0)
  await page.getByRole('button', { name: /^待复核/ }).click()
  await page.locator('#row-6').click()
  await page.keyboard.press('r')
  await page.getByRole('radio').first().check()
  await page.locator('#reason').fill('合成样例核对')
  await page.getByRole('button', { name: '确认复核' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^待复核/ })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('#row-6')).toHaveCount(0)
  const next = await detail.locator('h3').innerText()
  await page.reload()
  await expect(page.getByRole('button', { name: /^待复核/ })).toHaveAttribute('aria-pressed', 'true')
  await expect(detail.locator('h3')).toHaveText(next)
  // 复核的是筛选中最后一条，转到的上一条位于末尾，用 K 返回前一条
  await page.keyboard.press('k')
  await expect(detail.locator('h3')).not.toHaveText(next)
})

test('模型设置切换外发模式并保存，详情预览按模式列出外发证据，不发起模型调用', async ({ page, request }) => {
  const fields = [{ id: 2, table: 'ST_RIVER_R', code: 'Z', tableNote: '合成表描述', note: '合成字段描述' }]
  const created = await request.post('/api/tasks', { data: { name: '外发预览', fields } })
  const { id } = await created.json()
  const original = (await (await request.get('/api/model')).json()).settings
  try {
    await page.goto(`/?task=${id}`)
    const detail = page.getByRole('complementary', { name: '字段详情' })
    const sent = detail.locator('details', { hasText: '当前外发模式将发送的字段证据' })
    await sent.locator('summary').click()
    await expect(sent).toContainText('字段描述「合成字段描述」')
    await page.goto('/model/service')
    await page.getByText('严格', { exact: true }).click()
    await expect(page.locator('.rules')).toContainText('不发送输入的表描述')
    await page.getByRole('button', { name: '保存设置' }).click()
    await expect(page.getByRole('button', { name: '保存设置' })).toBeDisabled()
    await page.goto(`/fields/${id}`)
    await sent.locator('summary').click()
    // 有本地 SL 323 目录时只发标识，CI 仅有内置参考，严格模式跳过该行
    await expect(sent).toContainText(/字段标识 Z|严格模式不外发 SL 323 未定义的字段/)
    await expect(sent).not.toContainText('合成字段描述')
  } finally {
    await request.put('/api/model/settings', { data: original })
  }
})

test('复核结论批准为项目规则，新任务按规则匹配，旧任务不变，停用后新任务恢复待复核', async ({ page, request }) => {
  const fields = [{ id: 3, table: 'DEMO_IRR', code: 'IRNM', tableNote: '', note: '' }]
  const make = async () => (await (await request.post('/api/tasks', { data: { name: '项目规则', fields, demo: true } })).json())
  const old = await make()
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const detail = page.getByRole('complementary', { name: '字段详情' })
  let rule: number | undefined
  try {
    await page.goto(`/?task=${old.id}`)
    await button('人工复核').click()
    await page.getByRole('radio').last().check()
    await page.locator('#reason').fill('按取用水户管理')
    await button('确认复核').click()
    await button('批准为项目规则').click()
    await page.locator('#approver').fill('E2E')
    await page.locator('#scope').fill('合成样例')
    await button('确认批准').click()
    await expect(page.getByText(/已批准项目规则 #\d+/)).toBeVisible()
    const rules = await (await request.get('/api/rules?demo=true')).json()
    rule = rules.find((r: { disabledAt: string | null }) => !r.disabledAt).id

    const fresh = await make()
    expect(fresh.catalog.version).toMatch(/^demo-v1\+rules-r\d+$/)
    await page.goto(`/?task=${fresh.id}`)
    await expect(detail).toContainText('项目规则级别')
    await page.goto('/rules/catalog')
    await page.getByText('项目规则', { exact: true }).click()
    const table = page.getByRole('table', { name: '项目规则' })
    await expect(table).toContainText('生效中')
    await table.getByRole('button', { name: /停\s*用/ }).first().click()
    await page.locator('#disable-by').fill('E2E')
    await page.locator('#disable-reason').fill('回归结束')
    await page.getByRole('button', { name: /确认停用/ }).click()
    await expect(table).toContainText('已停用')
    rule = undefined
    // 已建任务保持原快照，停用后新建任务回到多条规则待复核
    expect((await (await request.get(`/api/tasks/${fresh.id}`)).json()).rows[0].status).toBe('已匹配')
    expect((await make()).rows[0].status).toBe('待复核')
  } finally {
    if (rule) await request.post(`/api/rules/${rule}/disable`, { data: { by: 'E2E', reason: '清理' } })
  }
})

test('批量选择后批量复核仅处理一致字段，其余说明原因，并可导出所选', async ({ page, request }) => {
  const fields = [
    { id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' },
    { id: 3, table: 'DEMO_RAIN', code: 'DRP', tableNote: '', note: '' },
    { id: 4, table: 'DEMO_IRR', code: 'IRNM', tableNote: '', note: '' },
  ]
  const created = await request.post('/api/tasks', { data: { name: '批量复核回归', demo: true, fields } })
  expect(created.status()).toBe(201)
  const task = await created.json()
  await page.goto(`/fields/${task.id}`)
  await page.getByRole('checkbox', { name: '选择 DEMO_STATION.STNM' }).check()
  await page.getByRole('checkbox', { name: '选择 DEMO_RAIN.DRP' }).check()
  await page.getByRole('checkbox', { name: '选择 DEMO_IRR.IRNM' }).check()
  const bar = page.getByRole('region', { name: '批量操作' })
  await expect(bar).toContainText('已选 3 条')
  await bar.getByRole('button', { name: '批量复核' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('radio').first().check()
  await dialog.locator('#batch-review-reason').fill('批量核对同一水文测站路径')
  await dialog.getByRole('button', { name: /确认复核/ }).click()
  await expect(page.getByText(/已批量复核 1 条，2 条跳过/)).toBeVisible()
  const fresh = await (await request.get(`/api/tasks/${task.id}`)).json()
  const byId = Object.fromEntries(fresh.rows.map((row: { id: number }) => [row.id, row]))
  expect(byId[2].status).toBe('已复核')
  expect(byId[3].status).toBe('已匹配')
  expect(byId[4].status).toBe('待复核')

  await page.getByRole('checkbox', { name: '选择 DEMO_RAIN.DRP' }).check()
  await expect(bar).toContainText('已选 1 条')
  const download = page.waitForEvent('download')
  await bar.getByRole('button', { name: '导出所选' }).click()
  const file = await download
  expect(file.suggestedFilename()).toContain('所选字段-1条.csv')
})
