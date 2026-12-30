import { expect, test } from 'vitest'
import { parseInput, exportCsv } from './csv'
import { samples } from './samples'

test('来源列可以乱序，答案列不能流入推断', () => {
  const data = parseInput('字段名,表描述,表名,字段描述,业务术语,分级\nZ,,ABC,"水位,m",别名,4级')
  expect(data.ignored).toEqual(['业务术语', '分级'])
  expect(data.fields).toEqual([{id: 2, table: 'ABC', code: 'Z', tableNote: '', note: '水位,m'}])
})

test('列重复或字段名缺失时定位问题', () => {
  expect(() => parseInput('表名,表名,表描述,字段名,字段描述')).toThrow('重复列：表名')
  expect(() => parseInput('表名,表描述,字段名,字段描述\nX,,,')).toThrow('第 2 条')
})

test('导出区分最低参考级别和已核定级别，并转义公式', () => {
  const result = { grade: 2, reference: true, path: '示例路径', source: '标准' }
  const csv = exportCsv([{
    ...samples[0], note: '=1+1', term: '示例', original: '示例', termSource: '测试',
    status: '待复核', reason: '仅标准参考', history: [], candidates: [result], result, relatedTerm: '',
  }], 'test-v1')
  expect(csv).toContain('test-v1,示例,测试,,示例路径 · 2 级 · 标准')
  expect(csv).toContain('示例路径,2,,,待复核,仅标准参考,标准')
  expect(csv).toContain("'=1+1")
})
