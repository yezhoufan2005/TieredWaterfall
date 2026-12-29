import { useEffect, useRef, useState } from 'react'
import { AppShell } from './app/AppShell'
import { navigate } from './app/router'
import { Button, Input, InputNumber, Modal, Segmented, Select, Switch, message } from 'antd'
import { ArrowLeft, Bot, CheckCheck, Download, FileText, History, PencilLine, Plus, RefreshCw, Send, ShieldCheck, Trash2 } from 'lucide-react'
import {
  adoptReportCandidate, createReport, createReportRule, disableReportRule, getReport, getReportModel,
  getReportRuleDiff, listReportRules, listReports, listReportTemplates, listTasks, previewReportRule,
  reportModelCalls, reportModelOutbound, reviewReport, retryReportParseJob, runReportModel, saveSettings,
  updateReportMetadata, uploadReportDocument,
  type ModelSettings, type Report, type ReportCallRecord, type ReportMetadata, type ReportModelState,
  type ReportRule, type ReportSummary, type ReportTemplate, type RuleDiffState, type RuleImpact,
  type TaskSummary,
} from './api'

type ContextItem = NonNullable<ReportMetadata['context']>[number]
type Association = NonNullable<ReportMetadata['associations']>[number]
type SceneKey = 'coverage' | 'precision' | 'scale' | 'depth' | 'importance'
type Dialog = 'create' | 'context' | 'review' | 'rules' | 'assist'

const contextKinds: ContextItem['kind'][] = [
  '关联部门', '精度', '规模', '深度', '覆盖度', '重要性', '事件场景', '脱敏', '其他',
]
const associationKinds: Association['kind'][] = ['同表关联', '跨表关联', '对象-位置', '对象-精度', '对象-时间', '其他']
const sceneKeys: [SceneKey, string][] = [
  ['coverage', '覆盖度'], ['precision', '精度'], ['scale', '规模'], ['depth', '深度'], ['importance', '重要性'],
]
const ruleFactors = ['关联部门', '精度', '规模', '深度', '覆盖度', '重要性', '事件场景', '脱敏', '字段关联', '其他'] as const
const ruleEffects = ['提级', '转复核', '说明'] as const

const emptyMeta = (): ReportMetadata => ({
  title: '', reportType: '', issuer: '', issuedAt: '', region: '', period: '', purpose: '',
  sharingScope: '内部使用', releaseForm: '原始明细', description: '', context: [],
  sceneProfile: {
    coverage: {value: '', source: ''}, precision: {value: '', source: ''}, scale: {value: '', source: ''},
    depth: {value: '', source: ''}, importance: {value: '', source: ''},
  },
  associations: [],
})

function MetadataForm({ value, onChange }: {
  value: ReportMetadata
  onChange: (next: ReportMetadata) => void
}) {
  const set = <K extends keyof ReportMetadata>(key: K, next: ReportMetadata[K]) =>
    onChange({ ...value, [key]: next })
  const context = value.context ?? []
  function setContext(index: number, next: ContextItem) {
    set('context', context.map((item, i) => i === index ? next : item))
  }
  const scene = value.sceneProfile ?? {}
  function setScene(key: SceneKey, next: {value?: string; source?: string}) {
    set('sceneProfile', {...scene, [key]: {...(scene[key] ?? {value: '', source: ''}), ...next}})
  }
  const associations = value.associations ?? []
  function setAssociation(index: number, next: Association) {
    set('associations', associations.map((item, i) => i === index ? next : item))
  }
  return <div className="report-form">
    <label>报告标题<Input value={value.title} onChange={e => set('title', e.target.value)} maxLength={256}/></label>
    <div className="report-form-grid">
      <label>报告类型<Input value={value.reportType} onChange={e => set('reportType', e.target.value)} placeholder="年度水资源公报 / 汛情简报"/></label>
      <label>编制单位<Input value={value.issuer} onChange={e => set('issuer', e.target.value)}/></label>
      <label>发布日期<Input value={value.issuedAt} onChange={e => set('issuedAt', e.target.value)} placeholder="2024-03"/></label>
      <label>区域<Input value={value.region} onChange={e => set('region', e.target.value)} placeholder="流域或行政区"/></label>
      <label>时间范围<Input value={value.period} onChange={e => set('period', e.target.value)} placeholder="2024年"/></label>
      <label>用途<Input value={value.purpose} onChange={e => set('purpose', e.target.value)}/></label>
      <label>共享范围<Select value={value.sharingScope} onChange={next => set('sharingScope', next)}
        options={['内部使用', '跨部门共享', '公开服务', '其他'].map(name => ({ value: name, label: name }))}/></label>
      <label>发布形式<Select value={value.releaseForm} onChange={next => set('releaseForm', next)}
        options={['原始明细', '汇总统计', '脱敏结果', '其他'].map(name => ({ value: name, label: name }))}/></label>
    </div>
    <label>报告说明<Input.TextArea rows={2} value={value.description} onChange={e => set('description', e.target.value)} maxLength={2000}/></label>
    <div className="context-head"><strong>场景画像</strong><span className="muted">定级要素由人工或解析结果填写，保留来源</span></div>
    {sceneKeys.map(([key, label]) => <div className="context-row scene-row" key={key}>
      <span className="context-kind">{label}</span>
      <Input value={scene[key]?.value ?? ''} onChange={e => setScene(key, {value: e.target.value})}
        placeholder={`${label}取值，例如高精度 / 全流域 / 大规模`}/>
      <Input value={scene[key]?.source ?? ''} onChange={e => setScene(key, {source: e.target.value})}
        placeholder="来源，例如报告说明第 3 节"/>
    </div>)}
    <div className="context-head">
      <strong>上下文项</strong>
      <Button size="small" icon={<Plus size={14}/>} onClick={() => set('context', [...context, {kind: '关联部门', value: '', source: ''}])}>添加</Button>
    </div>
    {context.length === 0 && <p className="muted">未填写上下文。报告级结论按字段最高级别和发布形式推导</p>}
    {context.map((item, index) => <div className="context-row" key={index}>
      <Select value={item.kind} onChange={next => setContext(index, {...item, kind: next})}
        options={contextKinds.map(kind => ({ value: kind, label: kind }))}/>
      <Input value={item.value} onChange={e => setContext(index, {...item, value: e.target.value})}
        placeholder="例如：多个业务部门 / 高精度 / 已脱敏"/>
      <Input value={item.source} onChange={e => setContext(index, {...item, source: e.target.value})}
        placeholder="来源，例如报告说明第 2 节"/>
      <Button type="text" aria-label="删除上下文项" icon={<Trash2 size={15}/>}
        onClick={() => set('context', context.filter((_, i) => i !== index))}/>
    </div>)}
    <div className="context-head">
      <strong>字段关联</strong>
      <Button size="small" icon={<Plus size={14}/>} onClick={() => set('associations', [...associations, {kind: '跨表关联', rowIds: [], description: '', source: ''}])}>添加</Button>
    </div>
    {associations.length === 0 && <p className="muted">未填写字段关联。跨表、对象-位置、对象-精度、对象-时间关联可触发组合放大校验</p>}
    {associations.map((item, index) => <div className="context-row association-row" key={index}>
      <Select value={item.kind} onChange={next => setAssociation(index, {...item, kind: next})}
        options={associationKinds.map(kind => ({ value: kind, label: kind }))}/>
      <Input value={item.rowIds.join(',')} onChange={e => setAssociation(index, {
        ...item,
        rowIds: e.target.value.split(/[,，\s]+/).map(Number).filter(n => Number.isInteger(n) && n > 0),
      })} placeholder="字段来源序号，如 2,3"/>
      <Input value={item.description} onChange={e => setAssociation(index, {...item, description: e.target.value})}
        placeholder="关联说明"/>
      <Input value={item.source} onChange={e => setAssociation(index, {...item, source: e.target.value})}
        placeholder="来源，例如表 1-2 说明"/>
      <Button type="text" aria-label="删除字段关联" icon={<Trash2 size={15}/>}
        onClick={() => set('associations', associations.filter((_, i) => i !== index))}/>
    </div>)}
  </div>
}

function CreateReportDialog({ taskId, close, busy, save }: {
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

function ContextDialog({ report, close, busy, save }: {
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

function ReviewDialog({ report, close, busy, save }: {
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

type RuleForm = {
  name: string
  factor: ReportRule['factor']
  match: string
  effect: ReportRule['effect']
  reason: string
  standard: string
  approver: string
  origin: string
}

const emptyRule = (): RuleForm => ({
  name: '', factor: '关联部门', match: '', effect: '提级', reason: '', standard: '', approver: '', origin: '',
})

function RulesDialog({ close }: { close: () => void }) {
  const [rules, setRules] = useState<ReportRule[]>([])
  const [form, setForm] = useState<RuleForm>(emptyRule)
  const [stopping, setStopping] = useState<{rule: ReportRule; by: string; reason: string}>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [impact, setImpact] = useState<RuleImpact>()

  function changeForm(patch: Partial<RuleForm>) {
    setForm({...form, ...patch})
    setImpact(undefined)
  }

  async function refresh() {
    setRules(await listReportRules(false))
  }

  useEffect(() => {
    let cancelled = false
    listReportRules(false).then(items => { if (!cancelled) setRules(items) }).catch(e => {
      if (!cancelled) setError(e instanceof Error ? e.message : '规则加载失败')
    })
    return () => { cancelled = true }
  }, [])

  async function submit(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await action(); await refresh() } catch (e) {
      setError(e instanceof Error ? e.message : '请求失败')
    } finally { setBusy(false) }
  }

  async function preview() {
    setBusy(true)
    setError('')
    try {
      setImpact(await previewReportRule({
        name: form.name.trim(), factor: form.factor, match: form.match.trim(), effect: form.effect,
        reason: form.reason.trim(), standard: form.standard.trim(), approver: form.approver.trim(),
        origin: form.origin.trim(), demo: false,
      }))
    } catch (e) {
      setError(e instanceof Error ? e.message : '规则影响预评估失败')
    } finally { setBusy(false) }
  }

  const valid = form.name.trim() && form.match.trim() && form.reason.trim() && form.approver.trim()
  return <Modal open title="报告级项目规则" width={780} onCancel={close}
    footer={<Button onClick={close}>关闭</Button>}>
    <p className="muted">规则在创建报告时冻结到快照，停用不影响已建报告，只影响之后新建报告；报告级规则只能提级、转复核或说明，不直接降级</p>
    {error && <div className="notice" role="alert">{error}</div>}
    <section>
      <h4>规则列表</h4>
      {rules.length === 0 && <p className="muted">尚未批准报告级项目规则</p>}
      {rules.map(rule => <div className="entry" key={rule.id}>
        <strong>#{rule.id} {rule.name} · {rule.factor}：{rule.match} · {rule.effect}</strong>
        <p>{rule.reason}</p>
        <small>批准人 {rule.approver} · {rule.approvedAt ? new Date(rule.approvedAt).toLocaleString() : ''}
          {rule.standard && ` · ${rule.standard}`}{rule.origin && ` · ${rule.origin}`}
          {rule.disabledAt ? ` · 已停用（${rule.disabledBy}：${rule.disabledReason}）` : ''}</small>
        {!rule.disabledAt && <Button size="small" onClick={() => setStopping({rule, by: '', reason: ''})}>停用</Button>}
      </div>)}
    </section>
    {stopping && <div className="entry">
      <strong>停用规则 #{stopping.rule.id}</strong>
      <div className="report-form-grid">
        <label>停用人<Input value={stopping.by} onChange={e => setStopping({...stopping, by: e.target.value})}/></label>
        <label>停用依据<Input value={stopping.reason} onChange={e => setStopping({...stopping, reason: e.target.value})}/></label>
      </div>
      <div className="report-actions">
        <Button size="small" danger disabled={busy || !stopping.by.trim() || !stopping.reason.trim()}
          onClick={() => void submit(async () => {
            await disableReportRule(stopping.rule.id, {by: stopping.by.trim(), reason: stopping.reason.trim()})
            setStopping(undefined)
          })}>确认停用</Button>
        <Button size="small" onClick={() => setStopping(undefined)}>取消</Button>
      </div>
    </div>}
    <div className="context-head"><strong>批准新规则</strong></div>
    <div className="report-form-grid">
      <label>规则名称<Input value={form.name} onChange={e => changeForm({name: e.target.value})}/></label>
      <label>命中要素<Select value={form.factor} onChange={next => changeForm({factor: next})}
        options={ruleFactors.map(name => ({value: name, label: name}))}/></label>
      <label>命中文本<Input value={form.match} onChange={e => changeForm({match: e.target.value})}/></label>
      <label>效果<Select value={form.effect} onChange={next => changeForm({effect: next})}
        options={ruleEffects.map(name => ({value: name, label: name}))}/></label>
      <label>审批人<Input value={form.approver} onChange={e => changeForm({approver: e.target.value})}/></label>
      <label>标准依据<Input value={form.standard} onChange={e => changeForm({standard: e.target.value})}
        placeholder="SL/T 864—2026 第 6.4 节"/></label>
    </div>
    <label>规则依据<Input.TextArea rows={2} value={form.reason} onChange={e => changeForm({reason: e.target.value})}/></label>
    <label>来源/批准场景<Input value={form.origin} onChange={e => changeForm({origin: e.target.value})}/></label>
    <div className="report-actions">
      <Button style={{marginTop: 10}} loading={busy} disabled={!valid} onClick={() => void preview()}>影响预评估</Button>
      <Button type="primary" style={{marginTop: 10}} loading={busy} disabled={!valid}
        onClick={() => void submit(async () => {
          await createReportRule({...form, name: form.name.trim(), match: form.match.trim(),
            reason: form.reason.trim(), approver: form.approver.trim(), standard: form.standard.trim(),
            origin: form.origin.trim(), demo: false})
          setForm(emptyRule())
          setImpact(undefined)
        })}>批准规则</Button>
    </div>
    {impact && <div className="entry">
      <strong>影响预评估：潜在匹配现有报告 {impact.matchedCount} 份</strong>
      <p className="muted">{impact.note}</p>
      {(impact.matchedReports ?? []).slice(0, 10).map(item => <p key={item.id}>
        #{item.id} {item.name} · {item.grade ?? '–'} 级 · {item.status}
      </p>)}
      {(impact.matchedReports ?? []).length > 10 && <p className="muted">仅显示前 10 份</p>}
      {(impact.conflicts ?? []).length > 0 && <p className="notice">
        与现有生效规则效果冲突：{(impact.conflicts ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}
      </p>}
    </div>}
  </Modal>
}

const count = new Intl.NumberFormat('zh-CN')
const stamp = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' })

function ReportAssistDialog({ report, busy, close, adopt }: {
  report: Report
  busy: boolean
  close: () => void
  adopt: (candidateIndex: number, reason: string) => Promise<void>
}) {
  const [model, setModel] = useState<ReportModelState>()
  const [settings, setSettings] = useState<ModelSettings>()
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)
  const [saving, setSaving] = useState(false)
  const [sent, setSent] = useState<Record<string, string> | string>()
  const [sentOpen, setSentOpen] = useState(false)
  const [calls, setCalls] = useState<ReportCallRecord[] | string>()
  const [callsOpen, setCallsOpen] = useState(false)
  const [adoptIndex, setAdoptIndex] = useState<number>()
  const [reason, setReason] = useState('')
  const [adopting, setAdopting] = useState(false)

  useEffect(() => {
    let cancelled = false
    getReportModel(report.id).then(next => {
      if (cancelled) return
      setModel(next)
      setSettings(next.settings)
    }).catch(e => {
      if (!cancelled) setError(e instanceof Error ? e.message : '模型状态加载失败')
    })
    return () => { cancelled = true }
  }, [report.id, report.version])

  // 外发预览依赖当前外发模式和报告版本，展开或版本变化时重新读取
  useEffect(() => {
    if (!sentOpen) return
    let cancelled = false
    reportModelOutbound(report.id).then(next => {
      if (!cancelled) setSent(next)
    }).catch(e => {
      if (!cancelled) setSent(e instanceof Error ? e.message : '外发预览加载失败')
    })
    return () => { cancelled = true }
  }, [report.id, report.version, sentOpen])

  // 生成或重新抽取后，已展开的调用记录需要重新读取
  useEffect(() => {
    if (!callsOpen) return
    let cancelled = false
    reportModelCalls(report.id).then(next => {
      if (!cancelled) setCalls(next)
    }).catch(e => {
      if (!cancelled) setCalls(e instanceof Error ? e.message : '调用记录加载失败')
    })
    return () => { cancelled = true }
  }, [report.id, report.version, callsOpen])

  async function loadSent() {
    try {
      setSent(await reportModelOutbound(report.id))
    } catch (e) {
      setSent(e instanceof Error ? e.message : '外发预览加载失败')
    }
  }

  async function loadCalls() {
    try {
      setCalls(await reportModelCalls(report.id))
    } catch (e) {
      setCalls(e instanceof Error ? e.message : '调用记录加载失败')
    }
  }

  const suggestion = model?.suggestion
  const valid = !!model?.valid && !!suggestion && !suggestion.error
  const dirty = !!settings && !!model && JSON.stringify(settings) !== JSON.stringify(model.settings)
  const blocked = model?.budgetLeft !== null && model?.budgetLeft !== undefined && model.budgetLeft <= 0

  async function generate() {
    setRunning(true)
    setError('')
    setAdoptIndex(undefined)
    try {
      const next = await runReportModel(report.id)
      setModel(next)
      setSettings(next.settings)
      if (callsOpen) void loadCalls()
      else setCalls(undefined)
    } catch (e) {
      setError(e instanceof Error ? e.message : '模型调用失败')
    } finally {
      setRunning(false)
    }
  }

  async function save() {
    if (!settings) return
    setSaving(true)
    setError('')
    try {
      const saved = await saveSettings(settings)
      setSettings(saved)
      const next = await getReportModel(report.id)
      setModel(next)
      if (sentOpen) void loadSent()
      else setSent(undefined)
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  async function confirmAdopt(index: number) {
    setAdopting(true)
    try {
      await adopt(index, reason.trim())
      setAdoptIndex(undefined)
      setReason('')
    } finally {
      setAdopting(false)
    }
  }

  return <Modal open title="报告模型辅助" width={760} onCancel={close} footer={null}>
    {error && <p className="error" role="alert">{error}</p>}
    {!model && !error && <p className="muted">正在载入…</p>}
    {model && !model.configured && <p className="notice">未配置模型服务。在仓库根目录 .env 中设置 TW_MODEL_BASE_URL、TW_MODEL_API_KEY、TW_MODEL_NAME 后重启后端；已存建议和调用记录仍可回看</p>}
    {model?.configured && <p className="muted">{model.model} · {model.host} · 提示版本 {model.promptVersion} · 今日已用 {count.format(model.usedToday)} token · 本报告已用 {count.format(model.reportUsed)} token{model.budgetLeft !== null && model.budgetLeft !== undefined && ` · 剩余预算 ${count.format(Math.max(model.budgetLeft, 0))} token`}</p>}

    <h3 className="model-heading">生成候选</h3>
    <div className="import-actions">
      <Button type="primary" icon={<Send size={15}/>} loading={running}
        disabled={!model?.configured || busy || blocked} onClick={() => void generate()}>
        {suggestion ? '重新抽取候选' : '从报告章节和表格抽取候选'}
      </Button>
    </div>
    <p className="muted">模型只从已解析章节、表格和本地视觉模型生成的图片描述提出上下文与定级要素候选，每条候选必须引用证据编号且取值能在引用原文中找到；严格模式不发送图片或视觉描述；模型不直接修改报告级别，人工采纳后才写入报告元数据并由规则重新推导</p>
    {suggestion && (suggestion.error
      ? <p className="error">生成失败：{suggestion.error}</p>
      : <>
        {!valid && <p className="notice">报告字段、原文或上下文已更新，该建议已失效，请重新抽取后再采纳</p>}
        {suggestion.summary && <p className="source">概述：{suggestion.summary}</p>}
        <p className="source">{suggestion.model} · {suggestion.promptVersion} · {suggestion.disclosure}模式 · {count.format(suggestion.tokens)} token · {stamp.format(new Date(suggestion.time))} 生成</p>
        {(suggestion.candidates ?? []).length === 0 && <p className="muted">模型未提出候选</p>}
        {(suggestion.candidates ?? []).map((candidate, index) => <div className="entry candidate-entry" key={`${candidate.kind}:${candidate.value}:${index}`}>
          <strong>{candidate.kind} · {candidate.value}</strong>
          <p>{candidate.reason}</p>
          <small>引用 {(candidate.evidence_ids ?? []).join('、')}</small>
          {valid && adoptIndex !== index && <Button size="small" icon={<CheckCheck size={14}/>} disabled={busy}
            onClick={() => { setAdoptIndex(index); setReason('') }}>采纳此候选</Button>}
          {valid && adoptIndex === index && <div className="adopt-panel">
            <label htmlFor="report-adopt-reason">采纳理由</label>
            <Input.TextArea id="report-adopt-reason" rows={2} maxLength={500} value={reason}
              onChange={e => setReason(e.target.value)} placeholder="例如：已核对报告原文第 2 节"/>
            <div className="report-actions">
              <Button size="small" type="primary" loading={adopting} disabled={!reason.trim() || busy}
                onClick={() => void confirmAdopt(index)}>确认采纳</Button>
              <Button size="small" onClick={() => setAdoptIndex(undefined)}>取消</Button>
            </div>
          </div>}
        </div>)}
      </>)}

    <h3 className="model-heading">外发与预算</h3>
    {settings && model && <div className="settings">
      <span>外发模式</span>
      <div>
        <Segmented options={['宽松', '严格']} value={settings.disclosure}
          onChange={value => setSettings({...settings, disclosure: value as ModelSettings['disclosure']})}/>
        {settings.disclosure === '宽松'
          ? <p className="muted">发送报告元数据、章节和表格摘录及字段任务简要信息</p>
          : <ul className="rules">{(model.strictRules ?? []).map(rule => <li key={rule}>{rule}</li>)}</ul>}
      </div>
      <label htmlFor="report-budget">调用预算</label>
      <div><Switch id="report-budget" checked={settings.budgetEnabled} onChange={budgetEnabled => setSettings({...settings, budgetEnabled})}/>
        <span className="muted"> {settings.budgetEnabled ? '超出任一预算时停止发起新调用' : '不限预算'}</span></div>
      <label htmlFor="report-daily">单日预算</label>
      <InputNumber id="report-daily" min={1000} step={100000} disabled={!settings.budgetEnabled} value={settings.dailyTokens}
        formatter={v => count.format(Number(v))} parser={v => Number(v?.replace(/\D/g, ''))} suffix="token"
        onChange={v => v && setSettings({...settings, dailyTokens: v})}/>
      <label htmlFor="report-task-budget">单报告预算</label>
      <InputNumber id="report-task-budget" min={1000} step={50000} disabled={!settings.budgetEnabled} value={settings.taskTokens}
        formatter={v => count.format(Number(v))} parser={v => Number(v?.replace(/\D/g, ''))} suffix="token"
        onChange={v => v && setSettings({...settings, taskTokens: v})}/>
    </div>}
    <div className="import-actions">
      <Button disabled={!dirty} loading={saving} onClick={() => void save()}>保存设置</Button>
    </div>

    <details className="evidence" onToggle={e => setSentOpen((e.target as HTMLDetailsElement).open)}>
      <summary>按当前外发模式将发送的报告证据</summary>
      {typeof sent === 'string' ? <p className="notice">{sent}</p> : sent
        ? Object.entries(sent).map(([key, text]) => <p key={key}><b>[{key}]</b> {text}</p>)
        : <p className="muted">正在载入…</p>}
    </details>

    <details className="evidence" onToggle={e => setCallsOpen((e.target as HTMLDetailsElement).open)}>
      <summary>回看已存报告调用记录</summary>
      {typeof calls === 'string' ? <p className="notice">{calls}</p> : !calls ? <p className="muted">正在载入…</p>
        : !calls.length ? <p className="muted">没有该报告的模型调用记录</p>
        : calls.map((call, i) => <div key={i} className="entry">
          <strong>{stamp.format(new Date(call.createdAt))}</strong>
          <p>{call.model} · {count.format(call.tokens)} token · {(call.latencyMs / 1000).toFixed(1)} 秒</p>
          <details><summary>发送内容</summary><pre className="call">{call.user}</pre></details>
          <details><summary>模型返回</summary><pre className="call">{call.reply}</pre></details>
        </div>)}
    </details>
  </Modal>
}

export function Reports({ taskId, reportId }: { taskId?: number; reportId?: number }) {
  const queryTask = Number(new URLSearchParams(location.search).get('task')) || undefined
  const activeTaskId = taskId ?? queryTask
  const [reports, setReports] = useState<ReportSummary[]>([])
  const [selected, setSelected] = useState<Report>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<Dialog | undefined>(() => new URLSearchParams(location.search).get('create') === '1' ? 'create' : undefined)
  const [uploading, setUploading] = useState(false)
  const [ruleDiff, setRuleDiff] = useState<RuleDiffState>()
  const [toast, context] = message.useMessage()
  const fileInput = useRef<HTMLInputElement>(null)

  async function refreshList(prefer?: number) {
    const items = await listReports()
    setReports(items)
    const target = prefer ?? reportId ?? items[0]?.id
    const next = items.find(item => item.id === target) ?? items[0]
    if (next) setSelected(await getReport(next.id))
    else setSelected(undefined)
  }

  useEffect(() => {
    let cancelled = false
    listReports().then(async items => {
      if (cancelled) return
      setReports(items)
      const next = items.find(item => item.id === reportId) ?? items[0]
      if (next) {
        const report = await getReport(next.id)
        if (!cancelled) setSelected(report)
      }
    }).catch(e => {
      if (!cancelled) setError(e instanceof Error ? e.message : '报告加载失败')
    })
    return () => { cancelled = true }
  }, [reportId])

  useEffect(() => {
    if (!selected) return
    const query = activeTaskId ? `?task=${activeTaskId}` : ''
    history.replaceState(null, '', `/reports/${selected.id}${query}`)
  }, [selected, activeTaskId])

  const selectedId = selected?.id
  const selectedVersion = selected?.version
  useEffect(() => {
    if (selectedId === undefined) return
    let cancelled = false
    getReportRuleDiff(selectedId).then(next => {
      if (!cancelled) setRuleDiff(next)
    }).catch(() => {
      if (!cancelled) setRuleDiff(undefined)
    })
    return () => { cancelled = true }
  }, [selectedId, selectedVersion])

  const parsing = (selected?.parseJobs ?? []).some(job => job.status === '排队中' || job.status === '解析中')
  useEffect(() => {
    if (selectedId === undefined || !parsing) return
    const id = selectedId
    let cancelled = false
    const timer = setInterval(async () => {
      try {
        const next = await getReport(id)
        if (cancelled) return
        setSelected(current => current?.id === id ? next : current)
        const active = (next.parseJobs ?? []).some(job => job.status === '排队中' || job.status === '解析中')
        if (!active) await refreshList(id)
      } catch {
        // 轮询失败时保留当前状态，下一次继续刷新
      }
    }, 1000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [selectedId, parsing])

  async function uploadDocument(file: File | undefined) {
    if (!file || !selected) return
    setUploading(true)
    try {
      const updated = await uploadReportDocument(selected.id, file)
      setSelected(updated)
      await refreshList(updated.id)
      toast.success('报告文件已加入后台解析，完成后自动刷新')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '报告文件解析失败')
    } finally {
      setUploading(false)
    }
  }

  async function retryJob(jobId: number) {
    if (!selected) return
    setBusy(true)
    try {
      const updated = await retryReportParseJob(selected.id, jobId)
      setSelected(updated)
      await refreshList(updated.id)
      toast.success('解析任务已重新加入后台执行')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '重试解析失败')
    } finally {
      setBusy(false)
    }
  }

  async function choose(id: number) {
    setBusy(true)
    try { setSelected(await getReport(id)) } catch (e) {
      toast.error(e instanceof Error ? e.message : '报告加载失败')
    } finally { setBusy(false) }
  }

  async function submit(action: () => Promise<void>) {
    setBusy(true)
    try { await action(); setDialog(undefined) } catch (e) {
      toast.error(e instanceof Error ? e.message : '请求失败')
    } finally { setBusy(false) }
  }

  const conclusion = selected?.conclusion
  return <AppShell route={selected ? { page: 'report', id: selected.id } : { page: 'reports' }} mode="SL/T 864 · 1 至 5 级">
    {context}
    <div className="page report-page">
    <div className="task">
      <div className="task-label"><h1>报告工作台</h1><span><FileText size={16}/>{selected?.name || '尚未创建报告'}</span></div>
      <div className="actions">
        <Button icon={<ArrowLeft size={15}/>} onClick={() => navigate(activeTaskId ? `/fields/${activeTaskId}` : '/fields')}>返回字段核对</Button>
        <Button icon={<ShieldCheck size={15}/>} onClick={() => setDialog('rules')}>报告规则</Button>
        <Button icon={<RefreshCw size={15}/>} onClick={() => void refreshList(selected?.id)}>刷新</Button>
        <Button type="primary" icon={<Plus size={15}/>} onClick={() => setDialog('create')}>新建报告</Button>
      </div>
    </div>
    <main>
      <div className="workspace report-list">
        <div className="tools"><strong>报告列表</strong><span className="muted">共 {reports.length} 份</span></div>
        {error && <div className="empty" role="alert">{error}</div>}
        {!error && <div className="list"><table className="records report-table" aria-label="报告列表">
          <thead><tr><th>报告</th><th>类型</th><th>级别</th><th>状态</th></tr></thead>
          <tbody>{reports.map(item => <tr key={item.id} aria-selected={item.id === selected?.id} onClick={() => void choose(item.id)}>
            <td><b>{item.name}</b><span className="muted report-path">{item.path || '未形成主路径'}</span></td>
            <td>{item.reportType || '–'}</td>
            <td>{item.grade ? `${item.grade} 级` : '–'}</td>
            <td><span className="status" data-status={item.status}>{item.status}</span></td>
          </tr>)}</tbody>
        </table>
        {reports.length === 0 && <div className="empty">还没有报告任务<Button type="link" onClick={() => setDialog('create')}>新建报告</Button></div>}
        </div>}
      </div>
      {selected && conclusion ? <aside aria-label="报告详情" className="details report-detail">
        <div className="detail-bar"><h2>报告详情</h2><small>#{selected.id} · v{selected.version}</small></div>
        <div className="detail-body">
          <div className="field-title"><h3>{selected.metadata.title}</h3>
            <span className="status" data-status={conclusion.status}>{conclusion.status}</span></div>
          <dl>
            <dt>报告类型</dt><dd>{selected.metadata.reportType || '未填写'}</dd>
            <dt>类型模板</dt><dd>{selected.template ? `${selected.template.name} · ${selected.template.version}` : '未指定'}</dd>
            <dt>编制单位</dt><dd>{selected.metadata.issuer || '未填写'}</dd>
            <dt>区域/时间</dt><dd>{selected.metadata.region || '–'} · {selected.metadata.period || '–'}</dd>
            <dt>共享/发布</dt><dd>{selected.metadata.sharingScope} · {selected.metadata.releaseForm}</dd>
            <dt>关联任务</dt><dd><a href={`/fields/${selected.taskId}`} onClick={event => { event.preventDefault(); navigate(`/fields/${selected.taskId}`) }}>字段任务 #{selected.taskId}</a></dd>
          </dl>
          <section>
            <h4><ShieldCheck size={17}/>报告级结论</h4>
            <strong>{conclusion.path || '未形成分类路径'}</strong>
            <div className="grade-row"><span>报告级别</span><b>{conclusion.grade ?? '–'} 级{conclusion.gradeLevel && ` · ${conclusion.gradeLevel}`}</b></div>
            <p className="source">基线：{conclusion.baselineGrade ?? '–'} 级 · {conclusion.baselinePath || '未形成'} · 目录 {selected.catalogVersion} · 规则 {selected.rulesVersion}</p>
            {conclusion.mixed && <p className="notice">报告包含多个分类路径：{(conclusion.paths ?? []).join('；')}</p>}
            {(conclusion.gaps ?? []).map(gap => <p className="notice" key={gap}>{gap}</p>)}
            <div className="report-actions">
              <Button size="small" icon={<PencilLine size={14}/>} onClick={() => setDialog('review')}>人工复核</Button>
              <Button size="small" icon={<FileText size={14}/>} onClick={() => setDialog('context')}>调整上下文</Button>
              <Button size="small" icon={<Bot size={14}/>} onClick={() => setDialog('assist')}>模型辅助</Button>
              <Button size="small" icon={<Download size={14}/>} href={`/api/reports/${selected.id}/export`}>导出报告</Button>
            </div>
          </section>
          <section>
            <h4><PencilLine size={16}/>调整依据</h4>
            {(conclusion.adjustments ?? []).length === 0 && <p className="muted">未触发额外调整，报告级别取字段最高级别</p>}
            {(conclusion.adjustments ?? []).map((item, index) => <div className="entry" key={`${item.ruleId}:${index}`}>
              <strong>{item.ruleId} · {item.title} · {item.effect}{item.conflictKind ? ` · ${item.conflictKind}` : ''}{item.fromGrade !== null && item.toGrade !== null && item.fromGrade !== item.toGrade ? `（${item.fromGrade} → ${item.toGrade} 级）` : ''}</strong>
              <p>{item.reason}</p><small>{item.standard}</small>
            </div>)}
          </section>
          <section>
            <h4><CheckCheck size={16}/>证据链</h4>
            {(conclusion.evidence ?? []).map((item, index) => <div className="entry" key={`${item.kind}:${item.ref}:${index}`}>
              <strong>{item.kind} · {item.label}</strong>
              <p>{item.detail}</p>
              {item.source && <small>{item.source}</small>}
            </div>)}
          </section>
          <section>
            <h4><FileText size={16}/>上下文与场景</h4>
            <p className="source">{selected.metadata.description || '未填写报告说明'}</p>
            {sceneKeys.map(([key, label]) => {
              const factor = selected.metadata.sceneProfile?.[key]
              return factor?.value ? <div className="entry" key={key}>
                <strong>场景 · {label}：{factor.value}</strong>
                {factor.source && <p>{factor.source}</p>}
              </div> : null
            })}
            {(selected.metadata.context ?? []).length === 0 && sceneKeys.every(([key]) => !selected.metadata.sceneProfile?.[key]?.value) &&
              <p className="muted">未记录上下文项与场景画像</p>}
            {(selected.metadata.context ?? []).map((item, index) => <div className="entry" key={index}>
              <strong>{item.kind}：{item.value}</strong>
              {item.source && <p>{item.source}</p>}
            </div>)}
            {(selected.metadata.associations ?? []).map((item, index) => <div className="entry" key={`a-${index}`}>
              <strong>{item.kind} · 字段 {item.rowIds.join('、')}</strong>
              <p>{item.description || '未填写关联说明'}</p>
              {item.source && <small>{item.source}</small>}
            </div>)}
          </section>
          <section>
            <h4><FileText size={16}/>报告原文与结构</h4>
            <p className="source">支持 PDF、DOCX、HTML、JSON、CSV、XLSX 和 PNG/JPG 图片；不保存原文件，解析结果保留页码、章节、表格与行号；长文件在后台解析，可继续操作；服务重启后未完成任务标为已中断；扫描件和图片未配置 OCR 时标为需人工补录</p>
            <div className="report-actions">
              <Button size="small" icon={<FileText size={14}/>} loading={uploading}
                onClick={() => fileInput.current?.click()}>上传原文/清单</Button>
              <input ref={fileInput} type="file" aria-label="上传报告文件" hidden
                accept=".pdf,.docx,.html,.htm,.json,.csv,.xlsx,.png,.jpg,.jpeg"
                onChange={e => { void uploadDocument(e.target.files?.[0]); e.target.value = '' }}/>
            </div>
            {(selected.parseJobs ?? []).length > 0 && <div className="parse-jobs">
              <p className="source">后台解析任务</p>
              {(selected.parseJobs ?? []).slice(0, 5).map(job => <div className="entry document-entry" key={`job-${job.id}`}>
                <strong>#{job.id} {job.filename} · {job.status}{job.documentStatus ? `（${job.documentStatus}）` : ''}</strong>
                <p>第 {job.attempts} 次解析{job.timeoutSeconds ? ` · 超时限制 ${job.timeoutSeconds} 秒` : ''}{job.durationMs != null ? ` · 耗时 ${(job.durationMs / 1000).toFixed(1)} 秒` : ''}</p>
                {job.message && <p className="notice">{job.message}</p>}
                {job.retryable && <div className="report-actions">
                  <Button size="small" loading={busy} onClick={() => void retryJob(job.id)}>重试解析</Button>
                </div>}
              </div>)}
            </div>}
            {(selected.documents ?? []).length === 0 ? <p className="muted">尚未上传报告原文或结构化清单</p> :
              (selected.documents ?? []).map(doc => <div className="entry document-entry" key={doc.id}>
                <strong>{doc.filename} · {doc.kind.toUpperCase()} · {doc.status}</strong>
                <p>{doc.method}{doc.pages ? ` · ${doc.pages} 页` : ''}</p>
                {(doc.issues ?? []).map(issue => <p className="notice" key={issue}>{issue}</p>)}
                {(doc.sections ?? []).length > 0 && <details>
                  <summary>章节片段 {(doc.sections ?? []).length} 个</summary>
                  {(doc.sections ?? []).slice(0, 20).map(item => <div className="document-item" key={item.id}>
                    <strong>{item.origin === '视觉' ? '视觉描述 · ' : ''}{item.heading || '正文片段'}</strong>
                    <small>{item.source}{item.page ? ` · 第 ${item.page} 页` : ''}</small>
                    {item.text && <p>{item.text}</p>}
                  </div>)}
                  {(doc.sections ?? []).length > 20 && <p className="muted">仅显示前 20 个片段</p>}
                </details>}
                {(doc.tables ?? []).length > 0 && <details>
                  <summary>表格 {(doc.tables ?? []).length} 张</summary>
                  {(doc.tables ?? []).slice(0, 10).map(table => <div className="document-item" key={table.id}>
                    <strong>{table.caption || '未命名表格'}</strong>
                    <small>{table.source}{table.page ? ` · 第 ${table.page} 页` : ''} · {(table.rows ?? []).length} 行</small>
                    {(table.headers ?? []).length > 0 && <div className="document-table-wrap">
                      <table className="document-table">
                        <thead><tr>{(table.headers ?? []).map((cell, i) => <th key={i}>{cell || '–'}</th>)}</tr></thead>
                        <tbody>{(table.rows ?? []).slice(0, 5).map((row, i) => <tr key={i}>
                          {(table.headers ?? []).map((_, j) => <td key={j}>{row[j] ?? ''}</td>)}
                        </tr>)}</tbody>
                      </table>
                    </div>}
                  </div>)}
                  {(doc.tables ?? []).length > 10 && <p className="muted">仅显示前 10 张表</p>}
                </details>}
              </div>)}
          </section>
          {ruleDiff && (ruleDiff.diff.changed || ruleDiff.preview.changedGrade || ruleDiff.preview.changedStatus) && <section>
            <h4><ShieldCheck size={16}/>规则版本差异</h4>
            <p className="source">冻结规则版本 {ruleDiff.diff.frozenVersion} · 当前生效规则版本 {ruleDiff.diff.currentVersion}</p>
            {(ruleDiff.diff.added ?? []).length > 0 && <p>新增规则：{(ruleDiff.diff.added ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}</p>}
            {(ruleDiff.diff.removed ?? []).length > 0 && <p>停用或变化规则：{(ruleDiff.diff.removed ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}</p>}
            {(ruleDiff.diff.unchanged ?? []).length > 0 && <p>未变化规则：{(ruleDiff.diff.unchanged ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}</p>}
            <p>按当前生效规则预评估：{ruleDiff.preview.grade ?? '–'} 级 · {ruleDiff.preview.status}（级别{ruleDiff.preview.changedGrade ? '变化' : '未变化'}，状态{ruleDiff.preview.changedStatus ? '变化' : '未变化'}）</p>
            <p className="muted">{ruleDiff.note}</p>
          </section>}
          <section>
            <h4><FileText size={16}/>模板检查</h4>
            {!selected.template ? <p className="muted">未指定报告类型模板</p> : <>
              <p className="source">模板 {selected.template.name} · {selected.template.version}，仅作人工核对清单，不改变报告结论</p>
              {(selected.templateHints ?? []).length === 0 ? <p className="muted">模板检查项均已满足</p> :
                (selected.templateHints ?? []).map(hint => <div className="entry" key={hint.code}>
                  <strong>{hint.kind} · {hint.label}</strong>
                  <p>{hint.message}</p>
                </div>)}
            </>}
          </section>
          <section>
            <h4><History size={16}/>复核记录</h4>
            {(selected.history ?? []).length === 0 ? <p className="muted">尚未人工复核</p> :
              (selected.history ?? []).map((item, index) => <div className="entry" key={index}>
                <strong>{item.decision} · {item.path || '–'} · {item.grade ?? '–'} 级</strong>
                <p>{item.reason} · {item.reviewer} · {new Date(item.time).toLocaleString()}</p>
              </div>)}
          </section>
        </div>
      </aside> : <aside className="details empty">请选择或新建报告</aside>}
    </main>
    {dialog === 'create' && <CreateReportDialog taskId={activeTaskId} busy={busy} close={() => setDialog(undefined)}
      save={(name, selectedTask, meta, templateId) => submit(async () => {
        const created = await createReport({ name, taskId: selectedTask, metadata: meta, templateId, demo: false, tendencies: false })
        await refreshList(created.id)
        setSelected(created)
      })}/>}
    {dialog === 'rules' && <RulesDialog close={() => setDialog(undefined)}/>}
    {selected && conclusion && dialog === 'context' && <ContextDialog report={selected} busy={busy}
      close={() => setDialog(undefined)} save={meta => submit(async () => {
        const updated = await updateReportMetadata(selected.id, { version: selected.version, metadata: meta })
        setSelected(updated)
        toast.success('报告上下文已更新，结论已重新推导')
      })}/>}
    {selected && dialog === 'assist' && <ReportAssistDialog report={selected} busy={busy}
      close={() => setDialog(undefined)} adopt={async (candidateIndex, reason) => {
        setBusy(true)
        try {
          const updated = await adoptReportCandidate(selected.id, { version: selected.version, candidateIndex, reason })
          setSelected(updated)
          await refreshList(updated.id)
          toast.success('已采纳模型候选，结论已重新推导')
        } catch (e) {
          toast.error(e instanceof Error ? e.message : '采纳失败')
        } finally {
          setBusy(false)
        }
      }}/>}
    {selected && dialog === 'review' && <ReviewDialog report={selected} busy={busy}
      close={() => setDialog(undefined)} save={(decision, path, grade, reviewer, reason) => submit(async () => {
        const updated = await reviewReport(selected.id, {
          version: selected.version, decision, path, grade, reviewer, reason,
        })
        setSelected(updated)
        await refreshList(updated.id)
        toast.success(decision === '转复核' ? '已转待复核' : '已保存报告级复核')
      })}/>}
    </div>
    </AppShell>
}
