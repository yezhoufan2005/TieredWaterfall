import { useEffect, useRef, useState } from 'react'
import { AutoComplete, Button, Checkbox, Input, Modal, Pagination, Segmented } from 'antd'
import { Download, FileSpreadsheet, Upload } from 'lucide-react'
import { columns, download, parseInput } from '../../lib/csv'
import { dialogGuard, DialogActions } from '../../components/dialog'
import { samples } from '../../lib/samples'
import { compileSearch, searchCells } from '../../lib/search'
import { EmptyState, HelpTip, Loading, Required, SearchInput } from '../../components/ui'
import {
  baseVersion, disableRule, getTendencies, listRules, previewExcel,
  type Approval, type Field, type ProjectRule, type RecordRow, type Review, type Rules, type Task, type TendencyStatus,
} from '../../lib/api'
import { dateTime as time } from '../../lib/format'

type Closable = { close: () => void }

export function ImportDialog({ close, load, busy, initialSample }: Closable & {
  busy: boolean
  initialSample?: boolean
  load: (fields: Field[], filename: string, tendencies: boolean) => void
}) {
  const initial = () => initialSample
    ? { fields: samples, ignored: [] as string[], name: '雨水情 · 合成样例' }
    : { fields: [] as Field[], ignored: [] as string[], name: '' }
  const [preview, setPreview] = useState(initial)
  const [error, setError] = useState('')
  const [reading, setReading] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  // 业务倾向由人工结果推导，带主观性，默认不勾选；合成样例不使用
  const [tendency, setTendency] = useState<TendencyStatus>()
  const [useTendency, setUseTendency] = useState(false)
  useEffect(() => { getTendencies().then(setTendency, () => setTendency(undefined)) }, [])
  const dirty = !!preview.name && preview.name !== initial().name || useTendency || !!preview.fields.length && !initialSample
  function reset() {
    setPreview(initial())
    setUseTendency(false)
    setError('')
  }

  // 连续选择文件时只采用最后一次读取结果
  const readSeq = useRef(0)
  async function read(file: File) {
    const seq = ++readSeq.current
    setReading(true)
    setError('')
    try {
      if (/\.xlsx?$/i.test(file.name)) {
        if (file.size > 5 * 1024 * 1024) throw new Error('工作簿超过 5 MB')
        const result = await previewExcel(file)
        if (seq !== readSeq.current) return
        setPreview({ ...result, name: `${file.name} · ${result.sheet}` })
      } else {
        if (!/\.csv$/i.test(file.name) || file.size > 1024 * 1024) {
          throw new Error('请选择 XLS、XLSX 或不超过 1 MB 的 UTF-8 CSV 文件')
        }
        const parsed = parseInput(await file.text())
        if (seq !== readSeq.current) return
        setPreview({ ...parsed, name: file.name })
      }
    } catch (e) {
      if (seq === readSeq.current) setError(e instanceof Error ? e.message : '无法读取文件')
    } finally {
      if (seq === readSeq.current) setReading(false)
    }
  }

  return <Modal centered open title="导入字段" width={680} confirmLoading={busy} onCancel={close}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? reset : undefined}><OkBtn/></DialogActions>}
    okText="导入并核对" okButtonProps={{ disabled: !preview.fields.length || !!error || reading }}
    onOk={() => load(preview.fields, preview.name, !initialSample && !!preview.name && useTendency)}>
    <div className="import-upload">
      <Button type="primary" icon={<Upload size={15}/>} loading={reading} disabled={busy}
        onClick={() => fileInput.current?.click()}>
        {preview.name ? '重新选择 Excel 或 CSV' : '选择 Excel 或 CSV'}
      </Button>
      <input ref={fileInput} type="file" hidden aria-label="选择 Excel 或 CSV" accept=".csv,.xls,.xlsx"
        disabled={reading || busy} onChange={e => {
          const file = e.target.files?.[0]
          if (file) void read(file)
          e.target.value = ''
        }}/>
      <Button type="link" icon={<Download size={15}/>} onClick={() => download('字段模板.csv', columns.join(',') + '\r\n')}>下载模板</Button>
    </div>
    {error ? <p className="error" role="alert">{error}</p> : !preview.fields.length
      ? <EmptyState icon={<FileSpreadsheet size={28}/>} title="选择 Excel 或 CSV 文件后预览字段清单"/>
      : <>
      <p className="preview-name"><FileSpreadsheet size={16}/>{preview.name} · {preview.fields.length} 个字段</p>
      <div className="preview"><table><thead><tr>{columns.map(name => <th key={name}>{name}</th>)}</tr></thead>
        <tbody>{preview.fields.slice(0, 4).map(r => <tr key={r.id}>
          <td>{r.table}</td><td>{r.tableNote || '–'}</td><td>{r.code}</td><td>{r.note || '–'}</td>
        </tr>)}</tbody></table></div>
      {!!preview.ignored.length && <p className="notice">不参与判断：{preview.ignored.join('、')}</p>}
      {!initialSample && preview.name && tendency && <div className="tendency-option">
        <Checkbox checked={useTendency} disabled={!tendency.available} onChange={e => setUseTendency(e.target.checked)}>
          启用业务倾向
        </Checkbox>
        <p className="muted">{tendency.available
          ? `从开发集人工结果归纳、且不与标准冲突的做法（${tendency.fields + tendency.terms} 项，${tendency.version}）。带主观性，命中的字段按倾向自动匹配，来源会注明“业务倾向”`
          : tendency.issue}</p>
      </div>}
    </>}
  </Modal>
}

export function ReviewDialog({ row, edit, save, close, busy, rules }: Closable & {
  busy: boolean; rules: Rules
  row: RecordRow; edit: boolean; save: (change: Review) => void
}) {
  const current = row
  const initialIndex = current.candidates.length === 1 && !row.relatedTerm ? 0 : -1
  const [term, setTerm] = useState(current.term)
  const [reason, setReason] = useState('')
  const [index, setIndex] = useState(initialIndex)
  const choice = edit ? undefined : current.candidates[index]
  const valid = reason.trim() && (edit ? term.trim() && term.trim() !== current.term : choice)
  const dirty = term !== current.term || !!reason || index !== initialIndex
  function reset() {
    setTerm(current.term)
    setReason('')
    setIndex(initialIndex)
  }
  // 弹窗标题与触发按钮文案一致
  const title = edit ? (row.term ? '修正业务术语' : '补充业务术语') : (row.status === '已复核' ? '重新复核' : '人工复核')
  return <Modal centered open title={title}
    onCancel={close} okText={edit ? '保存并重算' : '确认复核'} okButtonProps={{ disabled: !valid }}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? reset : undefined}><OkBtn/></DialogActions>}
    confirmLoading={busy} onOk={() => save({term: term.trim(), reason: reason.trim(), version: row.history.length, choice: edit ? null : index})}>
    <p className="code">{row.table}.{row.code}</p>
    {edit ? <>
      <label htmlFor="term"><span className="label-text">业务术语<Required/><HelpTip label="业务术语" text="字段的业务含义，由表清册或业务人员确认；只有术语确认后才进入分类分级"/></span></label>
      <div className="term-field">
        <AutoComplete id="term" value={term} onChange={value => setTerm(value)} maxLength={150} style={{ width: '100%' }} popupMatchSelectWidth
          options={Object.keys(rules).map(t => ({ value: t }))} filterOption={(input, option) => (option?.value ?? '').toLowerCase().includes(input.toLowerCase())}/>
      </div>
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
    <label htmlFor="reason"><span className="label-text">{edit ? '修改原因' : '复核依据'}<Required/><HelpTip label="复核依据" text="说明判断所依据的标准条目、业务用途或数据范围，记录会随复核历史保留"/></span></label>
    <Input.TextArea id="reason" rows={2} value={reason} onChange={e => setReason(e.target.value)} maxLength={500}/>
  </Modal>
}

export function ApproveDialog({ row, busy, close, save }: Closable & {
  row: RecordRow; busy: boolean; save: (approval: Approval) => void
}) {
  const initialReason = row.history.at(-1)?.reason ?? ''
  const [approver, setApprover] = useState('')
  const [scope, setScope] = useState('')
  const [reason, setReason] = useState(initialReason)
  const choice = row.history.at(-1)?.choice
  const valid = approver.trim() && scope.trim() && reason.trim()
  const dirty = !!approver || !!scope || reason !== initialReason
  function reset() {
    setApprover('')
    setScope('')
    setReason(initialReason)
  }
  return <Modal centered open title="批准为项目规则" okText="确认批准" onCancel={close} confirmLoading={busy}
    okButtonProps={{ disabled: !valid }}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? reset : undefined}><OkBtn/></DialogActions>}
    onOk={() => save({ version: row.history.length, approver: approver.trim(), scope: scope.trim(), reason: reason.trim() })}>
    <p className="code">{row.table}.{row.code}</p>
    <strong>{row.term}</strong>
    <p>{choice?.path} · {choice?.grade} 级</p>
    <p className="muted">写入项目扩展库，不改规则库原件。之后新建的任务中确认为该术语的字段按此规则匹配，已建任务保持原快照。批准后可在“标准与规则 · 项目规则”中停用</p>
    {row.history.at(-1)?.adopted && <p className="notice">该复核采纳了模型建议，批准即由你对规则负责，请核对标准依据</p>}
    <label htmlFor="approver"><span className="label-text">批准人<Required/></span></label>
    <Input id="approver" maxLength={100} value={approver} onChange={e => setApprover(e.target.value)}/>
    <label htmlFor="scope"><span className="label-text">适用范围<Required/><HelpTip label="适用范围" text="写明该规则适用的库表、业务范围或项目范围，便于之后核对是否适用"/></span></label>
    <Input id="scope" maxLength={500} value={scope} onChange={e => setScope(e.target.value)} placeholder="例如：本项目雨水情数据库中的灌区台账"/>
    <label htmlFor="approve-reason"><span className="label-text">批准依据<Required/></span></label>
    <Input.TextArea id="approve-reason" rows={2} maxLength={500} value={reason} onChange={e => setReason(e.target.value)}/>
  </Modal>
}


// 项目扩展库的当前状态，与本任务快照分开显示：停用只影响之后新建的任务
function ProjectRules({ catalog, all }: { catalog: Task['catalog']; all?: boolean }) {
  const demo = baseVersion(catalog) === 'demo-v1'
  const [rules, setRules] = useState<ProjectRule[]>()
  const [error, setError] = useState('')
  const [target, setTarget] = useState<number>()
  const [by, setBy] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let cancelled = false
    const request = all ? Promise.all([listRules(false), listRules(true)]).then(([real, demoRules]) => [...real, ...demoRules]) : listRules(demo)
    request.then(items => { if (!cancelled) { setError(''); setRules(items) } })
      .catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : '规则加载失败') })
    return () => { cancelled = true }
  }, [all, demo])
  // 快照中的候选来源写有规则编号，与后端 ProjectRule.candidate 一致
  const inTask = new Set(Object.values(catalog.projectRules ?? {}).map(c => c.source.match(/^项目扩展规则 #(\d+) /)?.[1]))

  async function disable(id: number) {
    setBusy(true)
    try {
      setError('')
      const updated = await disableRule(id, by.trim(), reason.trim())
      setRules(current => current?.map(r => r.id === id ? updated : r))
      setTarget(undefined)
      setReason('')
    } catch (e) {
      setError(e instanceof Error ? e.message : '停用失败')
    } finally {
      setBusy(false)
    }
  }

  return <>
    <p className="notice">项目规则由人工从已复核字段批准，优先于规则库，只对之后新建的{all ? '对应目录' : demo ? '演示' : '真实'}任务生效。停用后新任务不再使用，已建任务保持原快照</p>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="preview">
      <table aria-label="项目规则"><thead><tr><th>术语与规则</th><th>适用范围与依据</th><th>批准与状态</th><th></th></tr></thead>
        <tbody>{rules?.map(rule => {
          const active = !rule.disabledAt
          return <tr key={rule.id}>
            <td><b>#{rule.id} {rule.term}</b>{all && <small className="muted"> · {rule.demo ? '演示' : '真实'}</small>}<br/>{rule.path} · {rule.grade} 级</td>
            <td>{rule.scope}<br/><small>{rule.reason}</small><br/><small className="muted">{rule.origin}</small></td>
            <td>{rule.approver} · {time.format(new Date(rule.approvedAt))}<br/>
              <small>{active ? '生效中' : `已停用 · ${rule.disabledBy} · ${time.format(new Date(rule.disabledAt!))} · ${rule.disabledReason}`}</small>
              {inTask.has(String(rule.id)) && <><br/><small>本任务快照已包含</small></>}</td>
            <td>{active && <Button size="small" onClick={() => setTarget(rule.id)}>停用</Button>}</td>
          </tr>
        })}</tbody>
      </table>
      {rules && !rules.length && <EmptyState icon={<FileSpreadsheet size={28}/>} title="尚未批准项目规则" action={<small>在已复核字段的详情中可批准为项目规则</small>}/>}
      {!rules && !error && <Loading/>}
    </div>
    {target !== undefined && <div className="settings" role="group" aria-label="停用项目规则">
      <label htmlFor="disable-by">停用人</label>
      <Input id="disable-by" maxLength={100} value={by} onChange={e => setBy(e.target.value)}/>
      <label htmlFor="disable-reason">停用原因</label>
      <Input id="disable-reason" maxLength={500} value={reason} onChange={e => setReason(e.target.value)}/>
      <span/>
      <div className="import-actions">
        <Button danger loading={busy} disabled={!by.trim() || !reason.trim()} onClick={() => void disable(target)}>确认停用 #{target}</Button>
        <Button onClick={() => setTarget(undefined)}>取消</Button>
      </div>
    </div>}
  </>
}

export function RuleCatalog({ catalog, hideVersion, global }: {catalog: Task['catalog']; hideVersion?: boolean; global?: boolean}) {
  const [view, setView] = useState('规则候选')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(20)
  const project = view === '项目规则'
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
          ...Object.entries(catalog.projectRules ?? {}).map(([term, c]) => [term, c.path, `${c.grade} 级`, c.source]),
        ]
  const matcher = compileSearch(query)
  const matches = matcher ? entries.filter(row => matcher(searchCells(...row))) : entries
  return <>
    {!hideVersion && <p className="muted">任务目录 · {catalog.version}</p>}
    <div className="catalog-tools">
      <Segmented options={['规则候选', '标准字段', '标准参考', '项目规则']} value={view}
        onChange={value => {setView(value); setQuery(''); setPage(1)}}/>
      {!project && <SearchInput label="检索目录" placeholder={fields ? '表名、字段或定义' : references ? '路径、要素、级别或条件' : '术语、分类或来源'}
        value={query} onChange={value => { setQuery(value); setPage(1) }}/>}
    </div>
    {project ? <ProjectRules catalog={catalog} all={global}/> : <>
    {references && <p className="notice">附录 A 为最低参考，不是字段最终定级。附录 B 要素和重要性条件供核验，不凭名称自动认定</p>}
    <div className="preview split-table" key={`${view}-${page}-${query}`}>
      <div className="table-head">
        <table aria-label={`${view}表头`}>
          <colgroup><col/><col/><col/><col/></colgroup>
          <thead><tr>{headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
        </table>
      </div>
      <div className="table-body">
        <table aria-label={view}>
          <colgroup><col/><col/><col/><col/></colgroup>
          <tbody>{matches.slice((page - 1) * size, page * size).map(row =>
            <tr key={row.join('|')}>{row.map((v, i) => <td key={headers[i]}>{v}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {!matches.length && <EmptyState icon={<FileSpreadsheet size={28}/>} title={entries.length ? '没有符合条件的条目' : references ? '当前任务没有加载经过校对的 SL/T 864 参考项' : '当前任务未加载对应目录'}
        action={entries.length && query ? <Button onClick={() => { setQuery(''); setPage(1) }}>清除筛选</Button> : undefined}/>}
    </div>
    <div className="catalog-tools list-footer"><small>共 {matches.length} 条</small>
      <Pagination showSizeChanger pageSizeOptions={[10, 20, 50]} pageSize={size} current={page} total={matches.length}
        onChange={(next, nextSize) => { setPage(nextSize !== size ? 1 : next); setSize(nextSize) }}/>
    </div>
    </>}
  </>
}
