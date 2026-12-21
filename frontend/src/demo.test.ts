import { expect, test } from 'vitest'
import { parseInput, exportCsv } from './csv'
import { decision, revise, rules, samples } from './demo'

test('来源列可以乱序，答案列不能流入推断', () => {
  const data = parseInput('字段名,表描述,表名,字段描述,业务术语,分级\nZ,,ABC,"水位,m",别名,4级')
  expect(data.ignored).toEqual(['业务术语', '分级'])
  expect(data.fields).toEqual([{id: 2, table: 'ABC', code: 'Z', tableNote: '', note: '水位,m'}])
  expect(decision({...data.fields[0], history: []}).status).toBe('待确认')
})

test('列重复或字段名缺失时定位问题', () => {
  expect(() => parseInput('表名,表名,表描述,字段名,字段描述')).toThrow('重复列：表名')
  expect(() => parseInput('表名,表描述,字段名,字段描述\nX,,,')).toThrow('第 2 条')
})

test('同名字段区分所属表，参考级别不能冒充已复核', () => {
  const [live, forecast] = samples.slice(1, 3).map(field => decision({...field, history: []}))
  expect(live.result?.grade).toBe(2)
  expect(forecast.result?.grade).toBe(3)
  expect(live.status).toBe('待复核')
})

test('改术语后作废旧结论，不能套用上一术语的候选', () => {
  const row = {...samples[4], history: []}
  const choice = rules.get('灌区名称')![1]
  expect(decision(row).result).toBeUndefined()
  const confirmed = revise(row, {term: '灌区名称', choice, reason: '取用水户'})
  expect(decision(confirmed).status).toBe('已复核')
  expect(() => revise(confirmed, {term: '新术语', choice, reason: '改名'})).toThrow()
  const edited = revise(confirmed, {term: '新术语', reason: '改名'})
  expect(decision(edited).result).toBeUndefined()
  expect(edited.history).toHaveLength(2)
  expect(exportCsv([edited])).not.toContain(choice.path)
})
