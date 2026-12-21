import { expect, test } from '@playwright/test'

test('新任务保持来源隔离，复核持久化，术语修改使旧级别失效', async ({ page }) => {
  await page.goto('/')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('导入清单').click()
  await page.locator('input[type=file]').setInputFiles({
    name: 'sample.csv', mimeType: 'text/csv',
    buffer: Buffer.from('表名,表描述,字段名,字段描述,分级\nDEMO_IRR,灌区信息,IRNM,灌区名称,5级'),
  })
  await expect(page.getByText('不参与判断：分级')).toBeVisible()
  await button('导入并核对').click()
  const detail = page.getByRole('complementary', {name: '字段详情'})
  await expect(detail).toContainText('同一术语有多条规则')
  await button('人工复核').click()
  await page.getByRole('radio').last().check()
  await page.locator('#reason').fill('取用水户')
  await button('确认复核').click()
  await expect(detail).toContainText('人工确认级别')
  await page.reload()
  await expect(detail).toContainText('人工确认级别')
  await detail.locator('h4 button').click()
  await page.locator('#term').fill('新业务术语')
  await page.locator('#reason').fill('业务范围修正')
  await button('保存并重算').click()
  await expect(detail).toContainText('未覆盖该术语')
  await expect(page.locator('.grade-row')).toHaveCount(0)
  await button('导出结果').click()
  const download = page.waitForEvent('download')
  await page.getByRole('link', { name: '下载全部 XLSX' }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.xlsx$/)
  expect(await file.failure()).toBeNull()
})
