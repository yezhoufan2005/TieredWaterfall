import { expect, test } from '@playwright/test'

// 验收视口：1366×768、1440×900、1920×1080 下主要页面无横向溢出，关键区域可见
const viewports = [
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
]

for (const viewport of viewports) {
  test(`${viewport.width}×${viewport.height} 主要页面布局无遮挡`, async ({ page, request }) => {
    await page.setViewportSize(viewport)
    const created = await request.post('/api/tasks', {
      data: { name: `视口回归 ${viewport.width}`, demo: true, fields: [{ id: 2, table: 'DEMO_STATION', code: 'STNM', tableNote: '', note: '' }] },
    })
    expect(created.status()).toBe(201)
    const { id } = await created.json()

    const checkNoHorizontalOverflow = async () => {
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      expect(overflow).toBeLessThanOrEqual(1)
    }

    await page.goto('/')
    await expect(page.getByRole('heading', { name: '工作台', exact: true })).toBeVisible()
    await checkNoHorizontalOverflow()

    await page.goto('/fields')
    await expect(page.getByRole('table', { name: '字段任务列表', exact: true })).toContainText(`视口回归 ${viewport.width}`)
    await checkNoHorizontalOverflow()

    await page.goto(`/fields/${id}`)
    await expect(page.getByRole('complementary', { name: '字段详情' })).toBeVisible()
    await expect(page.getByRole('table', { name: '字段清单', exact: true })).toBeVisible()
    await checkNoHorizontalOverflow()

    await page.goto('/reports')
    await expect(page.getByRole('heading', { name: '报告任务', exact: true })).toBeVisible()
    await checkNoHorizontalOverflow()
  })
}
