import { useState } from 'react'
import { Button, Input, Modal } from 'antd'
import { Download, FileSpreadsheet, Upload } from 'lucide-react'
import { columns, download, parseInput } from './csv'
import { previewExcel, type Field, type RecordRow, type Review, type Rules } from './api'
import { samples } from './samples'

type Closable = { close: () => void }

export function ImportDialog({ close, load, busy }: Closable & {
  busy: boolean
  load: (fields: Field[], filename: string) => void
}) {
  const [preview, setPreview] = useState({ fields: samples, ignored: [] as string[], name: '' })
  const [error, setError] = useState('')
  const [reading, setReading] = useState(false)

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
    onOk={() => load(preview.fields, preview.name)}>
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
  const [index, setIndex] = useState(current.candidates.length === 1 ? 0 : -1)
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
      <p className="muted">保存后旧分类和级别失效，历史记录保留。</p>
    </> : <>
      <strong>{term}</strong>
      {current.candidates.map((option, i) => <label key={option.path} className="choice">
        <input name="choice" type="radio" checked={index === i} onChange={() => setIndex(i)}/>
        {option.path} · {option.grade} 级
      </label>)}
      {choice?.reference && <p className="notice">当前为最低参考级别，请核实适用场景后再确认。</p>}
    </>}
    <label htmlFor="reason">{edit ? '修改原因' : '复核依据'}</label>
    <Input.TextArea id="reason" rows={3} value={reason} onChange={e => setReason(e.target.value)} maxLength={500}/>
  </Modal>
}

export function RuleDialog({ close, rules }: Closable & {rules: Rules}) {
  return <Modal open title="标准与规则 · 演示条目" onCancel={close} width={720} footer={null}>
    <p>SL 323—2011 · 第 6.12 节表 53：ST_SED_R.S 对应含沙量，单位 kg/m³。</p>
    <div className="preview"><table><thead><tr><th>术语</th><th>分类路径</th><th>级别</th><th>来源</th></tr></thead>
      <tbody>{Object.entries(rules).flatMap(([term, candidates]) => candidates.map(option =>
        <tr key={term + option.path}><td>{term}</td><td>{option.path}</td>
          <td>{option.reference && '最低参考 '}{option.grade} 级</td><td>{option.source}</td></tr>))}</tbody>
    </table></div>
  </Modal>
}
