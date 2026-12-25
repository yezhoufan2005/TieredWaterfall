import { useEffect, useState } from 'react'
import { Button, Checkbox, Input, Modal, Pagination, Segmented } from 'antd'
import { Download, FileSpreadsheet, Search, Upload } from 'lucide-react'
import { columns, download, parseInput } from './csv'
import {
  getTendencies, listTasks, previewExcel,
  type Field, type RecordRow, type Review, type Rules, type Task, type TaskSummary, type TendencyStatus,
} from './api'
import { samples } from './samples'

type Closable = { close: () => void }

export function ImportDialog({ close, load, busy }: Closable & {
  busy: boolean
  load: (fields: Field[], filename: string, tendencies: boolean) => void
}) {
  const [preview, setPreview] = useState({ fields: samples, ignored: [] as string[], name: '' })
  const [error, setError] = useState('')
  const [reading, setReading] = useState(false)
  // 业务倾向由人工结果推导，带主观性，默认不勾选；合成样例不使用
  const [tendency, setTendency] = useState<TendencyStatus>()
  const [useTendency, setUseTendency] = useState(false)
  useEffect(() => { getTendencies().then(setTendency, () => setTendency(undefined)) }, [])

  async function read(file: File) {
    setReading(true)
    setError('')
    try {
      if (/\.xlsx?$/i.test(file.name)) {
        if (file.size > 5 * 1024 * 1024) throw new Error('工作簿超过 5 MB')
        const result = await previewExcel(file)
        setPreview({ ...result, name: `${file.name} · ${result.sheet}` })
      } else {
        if (!/\.csv$/i.test(file.name) || file.size > 1024 * 1024) {
          throw new Error('请选择 XLS、XLSX 或不超过 1 MB 的 UTF-8 CSV 文件')
        }
        setPreview({ ...parseInput(await file.text()), name: file.name })
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '无法读取文件')
    } finally {
      setReading(false)
    }
  }

  return <Modal open title="导入字段清单" width={680} confirmLoading={busy} onCancel={close} cancelText="取消"
    okText={preview.name ? '导入并核对' : '重新载入样例'} okButtonProps={{ disabled: !!error || reading }}
    onOk={() => load(preview.fields, preview.name, !!preview.name && useTendency)}>
    <div className="import-actions">
      <label className="file-picker"><Upload size={16}/>选择 Excel 或 CSV
        <input aria-label="选择 Excel 或 CSV" type="file" accept=".csv,.xls,.xlsx" disabled={reading || busy} onChange={e => {
          const file = e.target.files?.[0]
          if (file) void read(file)
          e.target.value = ''
        }}/>
      </label>
      <Button type="text" icon={<Download size={16}/>} onClick={() => download('字段模板.csv', columns.join(',') + '\r\n')}>下载模板</Button>
      <Button disabled={reading} onClick={() => { setError(''); setPreview({fields: samples, ignored: [], name: ''}) }}>使用样例</Button>
    </div>
    {error ? <p className="error" role="alert">{error}</p> : <>
      <p className="preview-name"><FileSpreadsheet size={16}/>{preview.name || '雨水情样例'} · {preview.fields.length} 个字段</p>
      <div className="preview"><table><thead><tr>{columns.map(name => <th key={name}>{name}</th>)}</tr></thead>
        <tbody>{preview.fields.slice(0, 4).map(r => <tr key={r.id}>
          <td>{r.table}</td><td>{r.tableNote || '–'}</td><td>{r.code}</td><td>{r.note || '–'}</td>
        </tr>)}</tbody></table></div>
      {!!preview.ignored.length && <p className="notice">不参与判断：{preview.ignored.join('、')}</p>}
      {preview.name && tendency && <div className="tendency-option">
        <Checkbox checked={useTendency} disabled={!tendency.available} onChange={e => setUseTendency(e.target.checked)}>
          启用业务倾向
        </Checkbox>
        <p className="muted">{tendency.available
          ? `从开发集人工结果归纳、且不与标准冲突的做法（${tendency.fields + tendency.terms} 项，${tendency.version}）。带主观性，命中的字段按倾向自动匹配，来源会注明“业务倾向”`
          : tendency.issue}</p>
      </div>}
    </>}
    <p className="muted">本机处理 · Excel 首张工作表 · 确认后新建任务</p>
  </Modal>
}

export function ReviewDialog({ row, edit, save, close, busy, rules }: Closable & {
  busy: boolean; rules: Rules
  row: RecordRow; edit: boolean; save: (change: Review) => void
}) {
  const current = row
  const [term, setTerm] = useState(current.term)
  const [reason, setReason] = useState('')
  const [index, setIndex] = useState(current.candidates.length === 1 && !row.relatedTerm ? 0 : -1)
  const choice = edit ? undefined : current.candidates[index]
  const valid = reason.trim() && (edit ? term.trim() && term.trim() !== current.term : choice)
  return <Modal open title={edit ? '修正业务术语' : '人工复核'} cancelText="取消"
    onCancel={close} okText={edit ? '保存并重算' : '确认复核'} okButtonProps={{ disabled: !valid }}
    confirmLoading={busy} onOk={() => save({term: term.trim(), reason: reason.trim(), version: row.history.length, choice: edit ? null : index})}>
    <p className="code">{row.table}.{row.code}</p>
    {edit ? <>
      <label htmlFor="term">业务术语</label>
      <input className="term-input" id="term" list="terms" value={term} onChange={e => setTerm(e.target.value)} maxLength={150}/>
      <datalist id="terms">{Object.keys(rules).map(t => <option key={t} value={t}/>)}</datalist>
      <p className="muted">保存后旧分类和级别失效，历史记录保留</p>
    </> : <>
      <strong>{term}</strong>
      {row.relatedTerm && <p className="notice">仅字段名「{row.relatedTerm}」相同，尚未确认适用范围</p>}
      <div className="preview">
        {current.candidates.map((option, i) => <label key={`${option.path}:${option.grade}`} className="choice">
          <input name="choice" type="radio" checked={index === i} onChange={() => setIndex(i)}/>
          <span>{option.path} · {option.grade} 级<br/><small>{option.source}</small></span>
        </label>)}
      </div>
      {choice?.reference && <p className="notice">当前为最低参考级别，请核实适用场景后再确认</p>}
    </>}
    <label htmlFor="reason">{edit ? '修改原因' : '复核依据'}</label>
    <Input.TextArea id="reason" rows={3} value={reason} onChange={e => setReason(e.target.value)} maxLength={500}/>
  </Modal>
}

export function RuleDialog({ close, catalog }: Closable & {catalog: Task['catalog']}) {
  const [view, setView] = useState('规则候选')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const fields = view === '标准字段'
  const references = view === '标准参考'
  const headers = fields
    ? ['表名与字段', '标准术语', '类型与单位', '定义与出处']
    : references
      ? ['参考路径或要素', '类型', '最低参考或核验条件', '标准出处']
      : ['术语检索键', '分类路径', '级别', '来源']
  const entries = fields
    ? Object.entries(catalog.fields ?? {}).map(([key, f]) => [key, `${f.tableName}-${f.name}`,
        [f.dataType, f.unit].join(' '), [f.description, f.source, f.caution].filter(Boolean).join(' · ')])
    : references
      ? [
          ...(catalog.standardReferences ?? []).map(item =>
            [item.path, '附录 A · 最低参考', `${item.minimumGrade} 级 · ${item.note}`, item.source]),
          ...(catalog.gradeFactors ?? []).map(item =>
            [`定级要素 · ${item.name}`, '附录 B · 参考因素', `${item.description}；${item.criteria}`, item.source]),
          ...(catalog.importanceReferences ?? []).map(item =>
            [`${item.grade} 级参考条件`, '附录 B · 重要性', item.scenario, item.source]),
        ]
      : [
          ...Object.entries(catalog.rules).flatMap(([term, options]) => options.map(c =>
            [term, c.path, `${c.reference ? '最低参考 ' : ''}${c.grade} 级`, c.source])),
          // 标准派生规则按标准字段键生效，只适用于本表定义的字段
          ...Object.entries(catalog.fieldRules ?? {}).map(([key, c]) => [key, c.path, `${c.grade} 级`, c.source]),
        ]
  const normalize = (text: string) => text.normalize('NFKC').replace(/\s/g, '').replace(/[—–]/g, '-').toUpperCase()
  const search = normalize(query)
  const matches = search ? entries.filter(row => row.some(cell => normalize(cell).includes(search))) : entries
  const size = 20
  return <Modal open title="标准与规则" onCancel={close} width={860} footer={null}>
    <p className="muted">任务目录 · {catalog.version}</p>
    <div className="catalog-tools">
      <Segmented options={['规则候选', '标准字段', '标准参考']} value={view}
        onChange={value => {setView(value); setQuery(''); setPage(1)}}/>
      <Input aria-label="检索目录" placeholder={fields ? '表名、字段或定义' : references ? '路径、要素、级别或条件' : '术语、分类或来源'} prefix={<Search size={15}/>}
        value={query} allowClear onChange={e => {setQuery(e.target.value); setPage(1)}}/>
    </div>
    {references && <p className="notice">附录 A 为最低参考，不是字段最终定级。附录 B 要素和重要性条件供核验，不能仅凭名称自动认定</p>}
    <div className="preview" key={`${view}-${page}-${query}`}>
      <table aria-label={view}><thead><tr>{headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{matches.slice((page - 1) * size, page * size).map(row =>
          <tr key={row.join('|')}>{row.map((v, i) => <td key={headers[i]}>{v}</td>)}</tr>)}</tbody>
      </table>
      {!matches.length && <p className="empty">{entries.length ? '没有匹配条目' : references ? '当前任务没有加载经过校对的 SL/T 864 参考项' : '当前任务未加载对应目录'}</p>}
    </div>
    <div className="catalog-tools"><small>共 {matches.length} 条</small>
      <Pagination simple hideOnSinglePage pageSize={size} current={page} total={matches.length} onChange={setPage}/>
    </div>
  </Modal>
}

const order = ['待确认', '待复核', '已匹配', '已复核']

export function TaskDialog({ close, current }: Closable & {current: number}) {
  const [tasks, setTasks] = useState<TaskSummary[]>()
  const [error, setError] = useState('')
  useEffect(() => { listTasks().then(setTasks).catch(e => setError(e.message)) }, [])
  const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })
  return <Modal open title="历史任务" onCancel={close} width={760} footer={null}>
    <p className="muted">任务保存在本机数据库，打开后沿用创建时的目录版本和复核记录</p>
    {error ? <p className="error" role="alert">{error}</p> : !tasks ? <p className="empty">正在载入…</p> : <div className="preview">
      <table aria-label="历史任务"><thead><tr><th>任务</th><th>目录版本</th><th>字段与状态</th><th></th></tr></thead>
        <tbody>{tasks.map(item => <tr key={item.id}>
          <td><b>#{item.id} {item.name}</b><br/><small>{item.createdAt ? time.format(new Date(item.createdAt)) : '创建时间未记录'}</small></td>
          <td><small className="code">{item.catalogVersion}</small></td>
          <td>{item.rows} 个<br/><small>{order.filter(name => item.statuses[name]).map(name => `${name} ${item.statuses[name]}`).join(' · ')}</small></td>
          <td>{item.id === current ? <small>当前任务</small> : <Button size="small" href={`?task=${item.id}`}>打开</Button>}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </Modal>
}
