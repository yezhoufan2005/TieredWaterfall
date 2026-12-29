import { useEffect, useState } from 'react'
import { Input, Modal, Select } from 'antd'
import {
  createReport, listReportTemplates, listTasks,
  type Report, type ReportMetadata, type ReportTemplate, type TaskSummary,
} from '../api'
import { emptyMeta, MetadataForm } from './shared'

export function CreateReportDialog({ taskId, close, busy, save }: {
  taskId?: number
  close: () => void
  busy: boolean
  save: (name: string, taskId: number, metadata: ReportMetadata, templateId?: string) => void
}) {
  const [name, setName] = useState('示例报告')
  const [selectedTask, setSelectedTask] = useState<number | undefined>(taskId)
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [templates, setTemplates] = useState<ReportTemplate[]>([])
  const [templateId, setTemplateId] = useState<string>()
  const [meta, setMeta] = useState<ReportMetadata>(emptyMeta)
  useEffect(() => {
    listTasks().then(items => { setTasks(items); setSelectedTask(current => current ?? items[0]?.id) }).catch(() => setTasks([]))
    listReportTemplates().then(items => setTemplates(items)).catch(() => setTemplates([]))
  }, [])
  return <Modal open title="新建报告任务" width={720} confirmLoading={busy} onCancel={close} cancelText="取消"
    okText="创建报告" okButtonProps={{disabled: !meta.title.trim() || !name.trim() || !selectedTask}}
    onOk={() => selectedTask && save(name.trim(), selectedTask, {...meta, title: meta.title.trim()}, templateId)}>
    <label>任务名称<Input value={name} onChange={e => setName(e.target.value)} maxLength={256}/></label>
    <label>关联字段任务<Select value={selectedTask} onChange={setSelectedTask} style={{width: '100%'}}
      options={tasks.map(task => ({ value: task.id, label: `#${task.id} ${task.name} · ${task.rows} 个字段${task.statuses ? ` · ${Object.entries(task.statuses).map(([k, v]) => `${k} ${v}`).join('，')}` : ''}` }))}/></label>
    <label>报告类型模板<Select value={templateId} allowClear placeholder="按报告类型自动匹配或不指定"
      onChange={value => setTemplateId(value)} style={{width: '100%'}}
      options={templates.map(item => ({ value: item.id, label: `${item.name} · ${item.version}` }))}/></label>
    <MetadataForm value={meta} onChange={setMeta}/>
    <p className="muted">模板只提供元数据、章节和表格缺失项提示，不替代规则、不自动补齐；模板版本随报告保存</p>
    <p className="muted">报告结论由关联字段任务的结果实时推导，不重复判定字段</p>
  </Modal>
}

export function ContextDialog({ report, close, busy, save }: {
  report: Report
  close: () => void
  busy: boolean
  save: (metadata: ReportMetadata) => void
}) {
  const [meta, setMeta] = useState<ReportMetadata>(report.metadata)
  return <Modal open title="调整报告上下文与场景" width={720} confirmLoading={busy} onCancel={close} cancelText="取消"
    okText="保存并重新推导" okButtonProps={{disabled: !meta.title.trim()}} onOk={() => save(meta)}>
    <p className="muted">保存后报告结论重新推导，原复核记录失效，便于比较场景调整对级别的影响</p>
    <MetadataForm value={meta} onChange={setMeta}/>
  </Modal>
}

export function ReviewDialog({ report, close, busy, save }: {
  report: Report
  close: () => void
  busy: boolean
  save: (decision: '确认' | '调整' | '转复核', path: string, grade: number | null, reviewer: string, reason: string) => void
}) {
  const [decision, setDecision] = useState<'确认' | '调整' | '转复核'>('确认')
  const [reviewer, setReviewer] = useState('')
  const [reason, setReason] = useState('')
  const [path, setPath] = useState(report.conclusion.path)
  const [grade, setGrade] = useState(report.conclusion.grade ?? 1)
  const valid = reviewer.trim() && reason.trim()
    && (decision !== '调整' || (path.trim() && grade >= 1 && grade <= 5))
  return <Modal open title="报告级人工复核" width={560} confirmLoading={busy} onCancel={close} cancelText="取消"
    okText="保存复核" okButtonProps={{disabled: !valid}}
    onOk={() => save(decision, path.trim(), grade, reviewer.trim(), reason.trim())}>
    <dl>
      <dt>当前级别</dt><dd>{report.conclusion.grade ?? '–'} 级 · {report.conclusion.gradeLevel || '待复核'}</dd>
      <dt>当前路径</dt><dd>{report.conclusion.path || '–'}</dd>
    </dl>
    <label>复核决定<Select value={decision} onChange={setDecision} style={{width: '100%'}}
      options={['确认', '调整', '转复核'].map(name => ({value: name, label: name}))}/></label>
    {decision === '调整' && <div className="report-form-grid">
      <label>分类路径<Input value={path} onChange={e => setPath(e.target.value)}/></label>
      <label>级别<Input type="number" min={1} max={5} value={grade} onChange={e => setGrade(Number(e.target.value))}/></label>
    </div>}
    <label>复核人<Input value={reviewer} onChange={e => setReviewer(e.target.value)} maxLength={256}/></label>
    <label>复核依据<Input.TextArea rows={3} value={reason} onChange={e => setReason(e.target.value)} maxLength={500}/></label>
  </Modal>
}

export { createReport }
