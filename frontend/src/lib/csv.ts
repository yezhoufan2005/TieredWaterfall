import Papa from 'papaparse'
import type { Field, RecordRow } from './api'

export const columns = ['表名', '表描述', '字段名', '字段描述']

export function parseInput(csv: string) {
  const { data, errors } = Papa.parse<string[]>(csv, { delimiter: ',' })
  if (errors.length) throw new Error('CSV 引号或分隔符不正确')
  const headers = data[0]?.map(value => value.trim()) ?? []
  const indexes = columns.map(name => {
    const index = headers.indexOf(name)
    if (index === -1 || headers.lastIndexOf(name) !== index) throw new Error(`缺少或重复列：${name}`)
    return index
  })
  const fields: Field[] = []
  data.slice(1).forEach((cells, i) => {
    if (cells.every(value => !value.trim())) return
    const id = i + 2
    if (cells.length !== headers.length) throw new Error(`第 ${id} 条记录与表头列数不符`)
    const [table, tableNote, code, note] = indexes.map(index => cells[index].trim())
    if (!table || !code) throw new Error(`第 ${id} 条记录缺少表名或字段名`)
    fields.push({ id, table, tableNote, code, note })
  })
  if (!fields.length) throw new Error('没有有效字段记录')
  if (fields.length > 2000) throw new Error('原型仅支持 2,000 行以内的 CSV')
  return { fields, ignored: headers.filter(name => !columns.includes(name)) }
}

// 复核说明附带采纳的模型和提示版本，与后端 XLSX 导出一致
const note = ({ history }: RecordRow) => {
  const last = history.at(-1)
  return last && (last.adopted ? `${last.reason}（采纳模型建议 · ${last.adopted}）` : last.reason)
}

export function exportCsv(rows: RecordRow[], version: string) {
  const data = rows.map(row => {
    const { term, status, result } = row
    return [row.id, row.table, row.tableNote, row.code, row.note, term, result?.path,
      result?.reference ? result.grade : '', result && !result.reference ? result.grade : '',
      status === '已复核' ? result?.grade : '', status, row.reason, result?.source, note(row),
      version, row.original, row.termSource, row.relatedTerm,
      row.candidates.map(c => `${c.path} · ${c.grade} 级 · ${c.source}`).join('\n')]
  })
  return Papa.unparse({
    fields: ['来源序号', ...columns, '业务术语', '分类路径', '最低参考级别', '规则级别', '人工确认级别', '状态', '待复核原因', '依据', '复核说明',
      '目录版本', '初始术语', '术语依据', '同名召回词', '候选与出处'], data,
  }, { escapeFormulae: true })
}

export function download(name: string, csv: string) {
  const url = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// 后端按 URL 生成的文件（XLSX/导出）通过临时链接触发浏览器下载
export function downloadUrl(url: string) {
  const link = document.createElement('a')
  link.href = url
  link.download = ''
  document.body.appendChild(link)
  link.click()
  link.remove()
}
