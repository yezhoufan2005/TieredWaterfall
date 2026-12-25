import { expect, test } from '@playwright/test'

// 性能预算：已加载任务切换筛选或打开详情的 P95 小于 500 毫秒，见路线图第 8 节。
// 计时包含 Playwright 指令往返，结果偏保守。耗时受机器负载影响，只在设置 TW_PERF=1 时运行，不进 CI
test.skip(!process.env.TW_PERF, '设置 TW_PERF=1 时运行')

const p95 = (values: number[]) => [...values].sort((a, b) => a - b)[Math.ceil(values.length * 0.95) - 1]

test('1,272 行合成任务切换筛选与打开详情的 P95', async ({ page, request }, info) => {
  // 合成数据按全量行数生成，混合表级参考、等价映射候选和未知表，不使用真实材料
  const tables = ['ST_RIVER_R', 'ST_RSVR_R', 'ST_PPTN_R', 'UNKNOWN_E']
  const codes = ['Z', 'Q', 'TM', 'STCD', 'DRP', 'X']
  const fields = Array.from({ length: 1272 }, (_, i) => ({
    id: i + 2, table: tables[i % tables.length], code: `${codes[i % codes.length]}${i % 7 ? '' : i}`, tableNote: '', note: '',
  }))
  const created = await request.post('/api/tasks', { data: { name: '性能测量', fields } })
  expect(created.status()).toBe(201)
  const { id } = await created.json()
  await page.goto(`/?task=${id}`)
  const rows = page.locator('table.records tbody tr')
  await expect(rows).toHaveCount(100)
  const detail = page.getByRole('complementary', { name: '字段详情' }).locator('h3')

  const filters: number[] = []
  const names = ['待复核', '待确认', '全部字段']
  for (let i = 0; i < 30; i++) {
    const name = names[i % names.length]
    const start = Date.now()
    await page.getByRole('button', { name: new RegExp(`^${name}`) }).click()
    await expect(page.getByRole('button', { name: new RegExp(`^${name}`) })).toHaveAttribute('aria-pressed', 'true')
    await expect(rows.first()).toBeVisible()
    filters.push(Date.now() - start)
  }

  const details: number[] = []
  for (let i = 0; i < 30; i++) {
    const row = rows.nth((i * 7) % 100)
    const code = (await row.locator('.field-key b').innerText()).trim()
    const table = (await row.locator('.field-key span').innerText()).trim()
    const start = Date.now()
    await row.locator('button').click()
    await expect(detail).toHaveText(`${table}.${code}`)
    details.push(Date.now() - start)
  }

  const result = { rows: fields.length, filterP95: p95(filters), detailP95: p95(details), filters, details }
  await info.attach('perf.json', { body: JSON.stringify(result), contentType: 'application/json' })
  console.log(JSON.stringify({ rows: result.rows, filterP95: result.filterP95, detailP95: result.detailP95 }))
  expect(result.filterP95).toBeLessThan(500)
  expect(result.detailP95).toBeLessThan(500)
})
