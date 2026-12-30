import { useEffect, useState } from 'react'
import { Button, Input, Modal, Radio, Select } from 'antd'
import { Download } from 'lucide-react'
import {
  createReport, listReportTemplates, listTasks,
  type Report, type ReportMetadata, type ReportTemplate, type TaskSummary,
} from '../api'
import { reportExportUrl } from '../api'
import { dialogGuard, DialogActions } from '../dialog'
import { samples } from '../samples'
import { FieldLabel, HelpTip, Required } from '../ui'
import { emptyMeta, MetadataForm } from './shared'

// 合成样例报告：与字段任务“使用样例”对齐，预填 12 条合成字段与演示元数据
export const sampleReportName = '演示报告 · 合成样例'
export const sampleReportMeta = (): ReportMetadata => ({
  ...emptyMeta(),
  title: '2024年示例水资源公报',
  reportType: '年度水资源公报',
  issuer: '演示单位',
  region: '演示流域',
  period: '2024年',
  purpose: '样例演示',
  sharingScope: '内部使用',
  releaseForm: '原始明细',
  description: '合成样例报告，用于演示报告级聚合、上下文调整、规则版本差异和人工复核边界',
})

export function CreateReportDialog({ taskId, sample, close, busy, save }: {
  taskId?: number
  sample?: boolean
  close: () => void
  busy: boolean
  save: (name: string, taskId: number | undefined, metadata: ReportMetadata, templateId?: string, sample?: boolean) => void
}) {
  const initialName = sample ? sampleReportName : '示例报告'
  const initialMeta = () => sample ? sampleReportMeta() : emptyMeta()
  const [name, setName] = useState(initialName)
  const [selectedTask, setSelectedTask] = useState<number | undefined>(taskId)
  const [initialTask, setInitialTask] = useState<number | undefined>(taskId)
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [templates, setTemplates] = useState<ReportTemplate[]>([])
  const [templateId, setTemplateId] = useState<string>()
  const [meta, setMeta] = useState<ReportMetadata>(initialMeta)
  useEffect(() => {
    if (!sample) {
      listTasks().then(items => {
        setTasks(items)
        if (taskId === undefined) {
          setSelectedTask(items[0]?.id)
          setInitialTask(items[0]?.id)
        }
      }).catch(() => setTasks([]))
    }
    listReportTemplates().then(items => setTemplates(items)).catch(() => setTemplates([]))
  }, [taskId, sample])
  const dirty = name !== initialName || selectedTask !== initialTask || templateId !== undefined
    || JSON.stringify(meta) !== JSON.stringify(initialMeta())
  function reset() {
    setName(initialName)
    setSelectedTask(initialTask)
    setTemplateId(undefined)
    setMeta(initialMeta())
  }
  const valid = !!meta.title.trim() && !!name.trim() && (!!sample || !!selectedTask)
  return <Modal centered open title="新建报告任务" width={720} wrapClassName="form-modal" confirmLoading={busy} onCancel={close}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? reset : undefined}><OkBtn/></DialogActions>}
    okText="新建报告任务" okButtonProps={{disabled: !valid}}
    onOk={() => valid && save(name.trim(), selectedTask, {...meta, title: meta.title.trim()}, templateId, sample)}>
    <div className="report-form">
      <div className="report-form-grid">
        <FieldLabel label="任务名称" required>
          <Input value={name} onChange={e => setName(e.target.value)} maxLength={256}/></FieldLabel>
        {sample
          ? <FieldLabel label="关联字段任务"><Input value={`合成样例 · ${samples.length} 个字段`} disabled/></FieldLabel>
          : <FieldLabel label="关联字段任务" required help="报告结论以该字段任务的复核结果为基线">
            <Select value={selectedTask} onChange={setSelectedTask} style={{width: '100%'}}
              placeholder="选择字段任务"
              options={tasks.map(task => ({ value: task.id, label: `#${task.id} ${task.name} · ${task.rows} 个字段${task.statuses ? ` · ${Object.entries(task.statuses).map(([k, v]) => `${k} ${v}`).join('，')}` : ''}` }))}/></FieldLabel>}
        <FieldLabel label="报告标题" required>
          <Input value={meta.title} onChange={e => setMeta({ ...meta, title: e.target.value })} maxLength={256}/></FieldLabel>
        <FieldLabel label="报告类型模板" help="按报告类型给出人工核对清单，不会改变报告结论；未指定时按报告类型自动匹配">
          <Select value={templateId} allowClear placeholder="按报告类型自动匹配或不指定"
            onChange={value => setTemplateId(value)} style={{width: '100%'}}
            options={templates.map(item => ({ value: item.id, label: `${item.name} · ${item.version}` }))}/></FieldLabel>
      </div>
      <MetadataForm value={meta} onChange={setMeta} basic hideTitle/>
    </div>
  </Modal>
}

export function ContextDialog({ report, close, busy, save }: {
  report: Report
  close: () => void
  busy: boolean
  save: (metadata: ReportMetadata) => void
}) {
  const [meta, setMeta] = useState<ReportMetadata>(report.metadata)
  const dirty = JSON.stringify(meta) !== JSON.stringify(report.metadata)
  return <Modal centered open title="调整上下文" width={820} wrapClassName="form-modal" confirmLoading={busy} onCancel={close}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? () => setMeta(report.metadata) : undefined}><OkBtn/></DialogActions>}
    okText="保存并重推" okButtonProps={{disabled: !meta.title.trim()}} onOk={() => save(meta)}>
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
  const dirty = decision !== '确认' || !!reviewer || !!reason
    || path !== report.conclusion.path || grade !== (report.conclusion.grade ?? 1)
  const valid = reviewer.trim() && reason.trim()
    && (decision !== '调整' || (path.trim() && grade >= 1 && grade <= 5))
  function reset() {
    setDecision('确认')
    setReviewer('')
    setReason('')
    setPath(report.conclusion.path)
    setGrade(report.conclusion.grade ?? 1)
  }
  return <Modal centered open title="人工复核" width={560} wrapClassName="form-modal" confirmLoading={busy} onCancel={close}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? reset : undefined}><OkBtn/></DialogActions>}
    okText="保存复核" okButtonProps={{disabled: !valid}}
    onOk={() => save(decision, path.trim(), grade, reviewer.trim(), reason.trim())}>
    <dl>
      <dt>当前级别</dt><dd>{report.conclusion.grade ?? '–'} 级 · {report.conclusion.gradeLevel || '待复核'}</dd>
      <dt>当前路径</dt><dd>{report.conclusion.path || '–'}</dd>
    </dl>
    <div className="report-form">
      <label><span className="label-text">复核决定<HelpTip label="复核决定" text="确认沿用当前结论；调整则改写分类路径和级别；转复核退回待复核状态等待补充依据"/></span>
        <Select value={decision} onChange={setDecision} style={{width: '100%'}}
          options={['确认', '调整', '转复核'].map(name => ({value: name, label: name}))}/></label>
      {decision === '调整' && <div className="report-form-grid">
        <label><span className="label-text">分类路径<Required/></span><Input value={path} onChange={e => setPath(e.target.value)}/></label>
        <label><span className="label-text">级别<Required/></span><Input type="number" min={1} max={5} value={grade} onChange={e => setGrade(Number(e.target.value))}/></label>
      </div>}
      <label><span className="label-text">复核人<Required/></span><Input value={reviewer} onChange={e => setReviewer(e.target.value)} maxLength={256}/></label>
      <label><span className="label-text">复核依据<Required/><HelpTip label="复核依据" text="说明依据的标准条目、业务用途或场景要素，记录会随复核历史保留"/></span>
        <Input.TextArea rows={2} value={reason} onChange={e => setReason(e.target.value)} maxLength={500}/></label>
    </div>
  </Modal>
}

type ExportPart = 'all' | 'conclusion' | 'fields'

// 导出报告：按内容部分导出 XLSX，完整版包含报告结论与字段依据两个工作表
export function ExportReportDialog({ report, close }: { report: Report; close: () => void }) {
  const [part, setPart] = useState<ExportPart>('all')
  function exportNow() {
    const link = document.createElement('a')
    link.href = reportExportUrl(report.id, part)
    link.download = ''
    document.body.appendChild(link)
    link.click()
    link.remove()
    close()
  }
  return <Modal centered open title="导出报告" width={520} onCancel={close}
    footer={<DialogActions><Button type="primary" icon={<Download size={15}/>} onClick={exportNow}>导出 XLSX</Button></DialogActions>}>
    <p>报告 #{report.id} · {report.metadata.title || report.name} · v{report.version} · 目录 {report.catalogVersion}</p>
    <div className="export-options">
      <fieldset>
        <legend>导出内容</legend>
        <Radio.Group value={part} onChange={e => setPart(e.target.value)}>
          <Radio value="all">完整报告<small>报告结论与字段依据两个工作表</small></Radio>
          <Radio value="conclusion">仅报告结论<small>结论、调整依据、证据链、上下文与复核历史</small></Radio>
          <Radio value="fields">仅字段依据<small>关联字段任务 #{report.taskId} 的字段核对结果</small></Radio>
        </Radio.Group>
      </fieldset>
    </div>
  </Modal>
}

export { createReport }
