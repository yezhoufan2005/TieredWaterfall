import { Button } from 'antd'
import { ChevronLeft, ChevronRight, Monitor, RotateCcw, X } from 'lucide-react'
import type { RecordRow } from './api'
import { usePresentation } from './presentation'

type Find = (table: string, code: string) => RecordRow | undefined

type Step = {
  table: string
  code: string
  title: string
  // 说明由当前行的判定结果生成，样例被复核或修改后如实反映，不预写结论
  text: (row: RecordRow, find: Find) => string
}

const outcome = (row: RecordRow) => row.result
  ? `${row.result.path} · ${row.result.grade} 级（${row.status === '已复核' ? '人工确认' : row.result.reference ? '最低参考' : '规则级别'}）`
  : '暂无分类分级结果'

export const steps: Step[] = [
  {
    table: 'ST_SED_R', code: 'S', title: '第一阶段：用表标识和字段标识定位标准字段',
    text: row => `${row.table}.${row.code} 识别为「${row.term || '未确认'}」，依据：${row.termSource}。`
      + '只有业务术语确认后才进入分类分级',
  },
  {
    table: 'ST_SED_R', code: 'S', title: '第二阶段：规则库没有条目时只给标准最低参考',
    text: row => `当前结果：${outcome(row)}，状态「${row.status}」${row.reason ? `，原因「${row.reason}」` : ''}。`
      + '最低参考不是最终级别，需结合数据规模、覆盖范围和使用场景由人工核定',
  },
  {
    table: 'ST_FORECAST_F', code: 'Z', title: '同名字段按所属表区分业务环节',
    text: (row, find) => {
      const live = find('ST_RIVER_R', 'Z')
      return `同为字段 Z：${live ? `实时表识别为「${live.term || '未确认'}」，${outcome(live)}；` : ''}`
        + `预报表识别为「${row.term || '未确认'}」，${outcome(row)}。不因字段名相同而复用另一业务的结论`
    },
  },
  {
    table: 'DEMO_IRR', code: 'IRNM', title: '同一术语有多条规则时不自动选择',
    text: row => `「${row.term}」有 ${row.candidates.length} 条候选：`
      + row.candidates.map(c => `${c.path} ${c.grade} 级`).join('；')
      + `。系统不取首条或最高级，状态「${row.status}」。可用“人工复核”选择候选并写明依据，记录保留在复核历史中`,
  },
  {
    table: 'ST_TEMP_E', code: 'RD3', title: '证据不足时停在第一阶段',
    text: row => `依据：${row.termSource}，状态「${row.status}」。`
      + '不用相似代码、历史结果或人工标签补答案，可补充业务术语后重新判定',
  },
  {
    table: 'DEMO_STATION', code: 'STNM', title: '完整术语唯一命中时复用规则',
    text: row => `「${row.term}」${row.status === '已匹配' ? '唯一命中' : '当前未唯一命中'}规则：${outcome(row)}，`
      + `来源 ${row.result?.source ?? '无'}。此规则为合成演示数据，不代表真实规则库`,
  },
]

export function Guide({ step, rows, go, reset, exit }: {
  step: number
  rows: RecordRow[]
  go: (delta: number) => void
  reset: () => void
  exit: () => void
}) {
  const find: Find = (table, code) => rows.find(r => r.table === table && r.code === code)
  const current = steps[step]
  const row = find(current.table, current.code)
  const { on, toggle } = usePresentation()
  return <section className="guide" aria-label="演示引导" aria-live="polite">
    <div className="guide-head">
      <span className="guide-badge">演示引导 · 合成样例</span>
      <small>{step + 1} / {steps.length}</small>
      <h2>{current.title}</h2>
      <div className="guide-actions">
        <Button size="small" icon={<ChevronLeft size={15}/>} disabled={!step} onClick={() => go(-1)}>上一步</Button>
        {step < steps.length - 1
          ? <Button size="small" type="primary" onClick={() => go(1)}>下一步<ChevronRight size={15}/></Button>
          : <Button size="small" type="primary" onClick={exit}>完成</Button>}
        <Button type="text" size="small" icon={<RotateCcw size={14}/>} onClick={reset}>重置样例</Button>
        <Button type="text" size="small" icon={<Monitor size={14}/>} aria-pressed={on} onClick={toggle}>投屏</Button>
        <Button type="text" size="small" aria-label="结束演示" icon={<X size={15}/>} onClick={exit}/>
      </div>
    </div>
    <p>{row ? current.text(row, find) : '当前任务没有该样例字段，请重置样例'}</p>
  </section>
}
