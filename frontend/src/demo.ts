// M0 的本地示例适配器。映射只适用于演示，不代表已解析完整标准或接通模型。
export type Field = {
  id: number
  table: string
  tableNote: string
  code: string
  note: string
}

export type Candidate = { path: string; grade: number; source: string; reference?: boolean }
export type Review = { term: string; choice?: Candidate; reason: string }
export type RecordRow = Field & { history: Review[] }

const realtime: Candidate = {
  path: '水利业务数据 / 水文 / 实时', grade: 2,
  source: 'SL/T 864—2026 · 表 A.1 · 第 10 页', reference: true,
}
const forecast = { ...realtime, path: '水利业务数据 / 水文 / 预报', grade: 3 }

export const rules = new Map<string, Candidate[]>([
  ['含沙量表-含沙量', [realtime]],
  ['河道水情表-水位', [realtime]],
  ['水情预报成果表-预报水位', [forecast]],
  ['灌区名称', [
    { path: '基础数据 / 水利工程 / 灌区', grade: 2, source: '业务术语规则库 · 灌区名称' },
    { path: '基础数据 / 其他管理对象 / 取用水户', grade: 3, source: '业务术语规则库 · 灌区名称' },
  ]],
  ['测站名称', [{ path: '水利基础数据 / 监测站（点） / 水文测站', grade: 2, source: '合成规则 · D01' }]],
  ['时段降水量', [{ ...realtime, source: '合成规则 · D02', reference: false }]],
  ['流域名称', [{ path: '基础数据 / 江河湖泊 / 流域', grade: 2, source: '合成规则 · D03' }]],
  ['日平均流量', [{ path: '水利业务数据 / 水文 / 整编', grade: 3, source: '合成规则 · D04' }]],
])

// 示例字段的四列元数据与术语对照分开；不读取外部人工答案。
const examples = [
  ['ST_SED_R', '含沙量表', 'S', '断面平均含沙量，单位 kg/m³', '含沙量表-含沙量'],
  ['ST_RIVER_R', '河道水情表', 'Z', '实时水位', '河道水情表-水位'],
  ['ST_FORECAST_F', '水情预报成果表', 'Z', '预报水位', '水情预报成果表-预报水位'],
  ['DEMO_STATION', '测站基本信息', 'STNM', '测站名称', '测站名称'],
  ['DEMO_IRR', '灌区信息', 'IRNM', '灌区名称', '灌区名称'],
  ['ST_TEMP_E', '', 'RD3', '', ''],
  ['DEMO_RAIN', '降雨监测', 'DRP', '时段降水量', '时段降水量'],
  ['DEMO_BASIN', '流域信息', 'BSNM', '流域名称', '流域名称'],
  ['DEMO_FLOW', '日流量统计', 'DQ', '日平均流量', '日平均流量'],
  ['DEMO_RAIN', '降雨监测', 'TM', '记录时间', ''],
  ['DEMO_STATION', '测站基本信息', 'TYPE', '测站类型', ''],
  ['DEMO_FLOW', '日流量统计', 'NOTE', '', ''],
]

export const samples: Field[] = examples.map(([table, tableNote, code, note], index) => ({
  id: index + 2, table, tableNote, code, note,
}))

export function originalTerm(field: Field) {
  return examples.find(([table, , code]) => table === field.table && code === field.code)?.[4] ?? ''
}

export function decision(row: RecordRow) {
  const last = row.history.at(-1)
  const term = last?.term ?? originalTerm(row)
  const candidates = rules.get(term) ?? []
  const unique = candidates.length === 1 ? candidates[0] : undefined
  const result = last?.choice ?? unique
  const status = last?.choice ? '已复核' : !term ? '待确认' : !unique || unique.reference ? '待复核' : '已匹配'
  return { term, candidates, result, status } as const
}

export function revise(row: RecordRow, review: Review): RecordRow {
  if (!review.term.trim() || !review.reason.trim()) throw new Error('请填写术语和复核理由')
  if (review.choice && !rules.get(review.term)?.includes(review.choice)) {
    throw new Error('该候选不属于当前术语')
  }
  return { ...row, history: [...row.history, review] }
}
