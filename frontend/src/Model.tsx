import { useEffect, useState } from 'react'
import { Button, Input, InputNumber, Modal, Progress, Segmented, Switch } from 'antd'
import { Bot, CheckCheck, RefreshCw, Send, Square } from 'lucide-react'
import {
  callRecords, fresh, getModel, outbound, saveSettings, taskUsage,
  type CallRecord, type ModelSettings, type ModelStatus, type RecordRow, type RunState, type Suggestion, type Task,
} from './api'
import { Elapsed } from './reports/shared'

const number = new Intl.NumberFormat('zh-CN')
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' })

// 审查通过的有效建议，可批量采纳
export const passed = (task: Task) => task.rows.filter(row => {
  const s = task.suggestions?.[row.id]
  return fresh(s, row) && s.assessment?.status === '通过'
})

export function ModelDialog({ task, run, busy, close, start, cancel, batch }: {
  task: Task
  run: RunState | null
  busy: boolean
  close: () => void
  start: (rows: number[] | null, retry: boolean) => void
  cancel: () => void
  batch: (rows: number[], reason: string) => void
}) {
  const [status, setStatus] = useState<ModelStatus>()
  const [settings, setSettings] = useState<ModelSettings>()
  const [used, setUsed] = useState<number>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [reason, setReason] = useState('')
  const running = run?.status === '运行中'

  useEffect(() => {
    getModel().then(s => { setStatus(s); setSettings(s.settings) }).catch(e => setError(e.message))
    taskUsage(task.id).then(u => setUsed(u.used ?? 0)).catch(() => setUsed(undefined))
  }, [task.id, run?.status, run?.done])

  const suggestions = task.suggestions ?? {}
  const pending = task.rows.filter(r => ['待确认', '待复核'].includes(r.status))
  const todo = pending.filter(r => !fresh(suggestions[r.id], r))
  const failed = pending.filter(r => suggestions[r.id]?.error)
  const ready = passed(task)
  const dirty = settings && status && JSON.stringify(settings) !== JSON.stringify(status.settings)

  async function save() {
    if (!settings) return
    setSaving(true)
    try {
      const saved = await saveSettings(settings)
      setStatus(s => s && {...s, settings: saved})
      setSettings(saved)
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return <Modal open title="模型建议" width={720} onCancel={close} footer={null}>
    {error && <p className="error" role="alert">{error}</p>}
    {status && !status.configured && <p className="notice">未配置模型服务。在仓库根目录 .env 中设置 TW_MODEL_BASE_URL、TW_MODEL_API_KEY、TW_MODEL_NAME 后重启后端</p>}
    {status?.configured && <p className="muted">{status.model} · {status.host} · 提示版本 {status.promptVersion} · 今日已用 {number.format(status.usedToday)} token{used !== undefined && ` · 本任务已用 ${number.format(used)} token`}</p>}

    <h3 className="model-heading">运行</h3>
    {run && <div className="run" aria-live="polite">
      <div className="run-head"><b>批次 #{run.id} · {run.status}</b>
        <small>{run.model} · {run.disclosure}模式 · {number.format(run.tokens)} token</small></div>
      <Progress percent={run.total ? Math.round((run.done + run.skipped) / run.total * 100) : 100} size="small"
        status={running ? 'active' : run.status === '已完成' ? 'success' : 'normal'}/>
      <small>已完成 {run.done} / {run.total}{run.failed ? ` · 失败 ${run.failed}` : ''}{run.skipped ? ` · 跳过 ${run.skipped}` : ''}{running && ` · 已用 `}{running && <Elapsed start={run.createdAt} active={running}/>}{run.message && ` · ${run.message}`}</small>
    </div>}
    <div className="import-actions">
      {running
        ? <Button icon={<Square size={14}/>} onClick={cancel}>停止运行</Button>
        : <Button type="primary" icon={<Send size={15}/>} disabled={!status?.configured || !todo.length || busy}
            onClick={() => start(null, false)}>{todo.length ? `为 ${todo.length} 条待处理字段生成建议` : '待处理字段均已有建议'}</Button>}
      {!running && !!failed.length && <Button icon={<RefreshCw size={14}/>} disabled={busy}
        onClick={() => start(failed.map(r => r.id), true)}>重试失败的 {failed.length} 条</Button>}
    </div>
    <p className="muted">待确认行建议业务术语，待复核行建议分类路径和级别。分类分级建议按模型审查结果与人工复核区分；“仅标准参考”可按设置跳过模型审查，但仍需人工判断，采纳时须填写依据</p>

    <h3 className="model-heading">批量采纳</h3>
    {ready.length ? <>
      <p>审查通过的有效建议 {ready.length} 条：术语 {ready.filter(r => suggestions[r.id].stage === '术语').length} 条，分类分级 {ready.filter(r => suggestions[r.id].stage === '分类分级').length} 条。分类分级建议采纳后为已复核，术语建议采纳后按新术语重新判定。每行记录模型和提示版本</p>
      <label htmlFor="batch-reason">统一复核依据</label>
      <Input.TextArea id="batch-reason" rows={2} maxLength={500} value={reason} onChange={e => setReason(e.target.value)}
        placeholder="例如：已逐条抽查模型理由与 SL 323 定义一致"/>
      <div className="import-actions">
        <Button type="primary" icon={<CheckCheck size={15}/>} disabled={!reason.trim() || busy || running}
          onClick={() => batch(ready.map(r => r.id), reason.trim())}>采纳 {ready.length} 条</Button>
      </div>
    </> : <p className="muted">暂无审查通过的有效建议</p>}

    <h3 className="model-heading">外发与预算</h3>
    {settings && <div className="settings">
      <span>外发模式</span>
      <div>
        <Segmented options={['宽松', '严格']} value={settings.disclosure}
          onChange={value => setSettings({...settings, disclosure: value as ModelSettings['disclosure']})}/>
        {settings.disclosure === '宽松'
          ? <p className="muted">发送输入的表描述、字段描述和同表字段，以及标准摘录和规则术语</p>
          : <ul className="rules">{status?.strictRules.map(rule => <li key={rule}>{rule}</li>)}</ul>}
      </div>
      <label htmlFor="budget">调用预算</label>
      <div><Switch id="budget" checked={settings.budgetEnabled} onChange={budgetEnabled => setSettings({...settings, budgetEnabled})}/>
        <span className="muted"> {settings.budgetEnabled ? '超出任一预算时停止发起新调用' : '不限预算'}</span></div>
      <label htmlFor="daily">单日预算</label>
      <InputNumber id="daily" min={1000} step={100000} disabled={!settings.budgetEnabled} value={settings.dailyTokens}
        formatter={v => number.format(Number(v))} parser={v => Number(v?.replace(/\D/g, ''))} suffix="token"
        onChange={v => v && setSettings({...settings, dailyTokens: v})}/>
      <label htmlFor="task-budget">单任务预算</label>
      <InputNumber id="task-budget" min={1000} step={50000} disabled={!settings.budgetEnabled} value={settings.taskTokens}
        formatter={v => number.format(Number(v))} parser={v => Number(v?.replace(/\D/g, ''))} suffix="token"
        onChange={v => v && setSettings({...settings, taskTokens: v})}/>
      <label htmlFor="concurrency">并发请求</label>
      <InputNumber id="concurrency" min={1} max={8} value={settings.concurrency}
        onChange={v => v && setSettings({...settings, concurrency: v})}/>
    </div>}
    <div className="import-actions">
      <Button disabled={!dirty} loading={saving} onClick={save}>保存设置</Button>
      {running && dirty && <small>运行中的批次沿用启动时的设置</small>}
    </div>
  </Modal>
}

export function SuggestionView({ task, row, suggestion, configured, running, generate, adopt }: {
  task: Task
  row: RecordRow
  suggestion?: Suggestion
  configured: boolean
  running: boolean
  generate: () => void
  adopt: () => void
}) {
  const [sent, setSent] = useState<Record<string, string> | string>()
  const [calls, setCalls] = useState<CallRecord[] | string>()
  const pending = ['待确认', '待复核'].includes(row.status)
  if (!suggestion && !pending) return null
  const valid = fresh(suggestion, row)
  // 采纳会新增一条复核记录，使建议的行版本落后一条
  const adopted = !!suggestion && suggestion.basis.version === row.history.length - 1 && !!row.history.at(-1)?.adopted
  const { term, proposal, assessment } = suggestion ?? {}

  return <section>
    <h4><Bot size={17}/>模型建议
      {pending && configured && <Button type="link" size="small" disabled={running} icon={<RefreshCw size={13}/>} onClick={generate}>
        {suggestion ? '重新生成' : '生成'}</Button>}
    </h4>
    {!suggestion ? <p className="muted">{configured ? '尚未生成建议' : '未配置模型服务'}</p> : suggestion.error
      ? <p className="error">生成失败：{suggestion.error}</p> : <>
      {adopted ? <p className="source"><CheckCheck size={14}/>已采纳该建议，见复核记录</p>
        : !valid && <p className="notice">该字段在生成建议后已被复核或修改术语，建议已失效</p>}
      <strong>{term ? term.term : proposal && `${proposal.path} · ${proposal.grade} 级`}</strong>
      {assessment && <span className="assessment" data-status={assessment.status}>{assessment.status === '未审查' ? '未审查' : `审查${assessment.status}`}</span>}
      {term && <p>{term.reason}</p>}
      {proposal && <><p><b>分类理由</b> {proposal.classification_reason}</p><p><b>定级理由</b> {proposal.grading_reason}</p></>}
      {assessment?.feedback && <p className="muted">{assessment.status === '未审查' ? '跳过说明：' : '审查意见：'}{assessment.feedback}</p>}
      <p className="source">引用 {(term ?? proposal)?.evidence_ids.join('、')} · {suggestion.model} · {suggestion.promptVersion} · {suggestion.disclosure}模式 · {number.format(suggestion.tokens)} token{suggestion.rounds > 1 && ` · ${suggestion.rounds} 轮`}</p>
      <p className="muted">已存记录 · {time.format(new Date(suggestion.time))} 生成，查看时不重新调用模型</p>
      {valid && <p className="notice">{assessment?.status === '未审查' ? '该建议未经过模型审查，采纳前请自行核对标准依据' : assessment?.status !== '通过' ? '模型审查未通过，采纳前请自行核对并承担判断责任' : ''}</p>}
      {valid && <Button className="adopt" icon={<CheckCheck size={15}/>} onClick={adopt}>采纳建议</Button>}
    </>}
    {suggestion && <details className="evidence" onToggle={e => {
      if (!(e.target as HTMLDetailsElement).open || calls) return
      callRecords(task.id, row.id).then(setCalls).catch(error => setCalls(error.message))
    }}>
      <summary>回看已存调用记录</summary>
      {typeof calls === 'string' ? <p className="notice">{calls}</p> : !calls ? <p className="muted">正在载入…</p>
        : !calls.length ? <p className="muted">没有该字段的调用记录</p>
        : calls.map((call, i) => <div key={i} className="entry">
          <strong>批次 #{call.runId} · {time.format(new Date(call.createdAt))}</strong>
          <p>{call.model} · {number.format(call.tokens)} token · {(call.latencyMs / 1000).toFixed(1)} 秒</p>
          <details><summary>发送内容</summary><pre className="call">{call.user}</pre></details>
          <details><summary>模型返回</summary><pre className="call">{call.reply}</pre></details>
        </div>)}
    </details>}
    {pending && <details className="evidence" onToggle={e => {
      if (!(e.target as HTMLDetailsElement).open) return
      outbound(task.id, row.id).then(setSent).catch(error => setSent(error.message))
    }}>
      <summary>按当前外发模式将发送的字段证据</summary>
      {typeof sent === 'string' ? <p className="notice">{sent}</p> : sent
        ? Object.entries(sent).map(([key, text]) => <p key={key}><b>[{key}]</b> {text}</p>)
        : <p className="muted">正在载入…</p>}
      <p className="muted">另附 SL/T 864 参考与定级要素摘录、规则库术语或分类路径</p>
    </details>}
  </section>
}

export function AdoptDialog({ row, suggestion, busy, close, save }: {
  row: RecordRow
  suggestion: Suggestion
  busy: boolean
  close: () => void
  save: (reason: string) => void
}) {
  const [reason, setReason] = useState('')
  const { term, proposal } = suggestion
  return <Modal open title="采纳模型建议" cancelText="取消" okText="确认采纳" onCancel={close} confirmLoading={busy}
    okButtonProps={{ disabled: !reason.trim() }} onOk={() => save(reason.trim())}>
    <p className="code">{row.table}.{row.code}</p>
    <strong>{term ? `业务术语：${term.term}` : proposal && `${proposal.path} · ${proposal.grade} 级`}</strong>
    <p className="muted">{term ? '采纳后按新术语重新判定分类分级' : '采纳后状态为已复核'}，复核记录保留模型与提示版本</p>
    {suggestion.assessment?.status !== '通过' && <p className="notice">{suggestion.assessment?.status === '未审查' ? '该建议跳过了模型审查，请自行核对标准依据后再采纳' : `模型审查结论为「${suggestion.assessment?.status}」，请核实意见后再采纳`}</p>}
    <label htmlFor="adopt-reason">复核依据</label>
    <Input.TextArea id="adopt-reason" rows={3} maxLength={500} value={reason} onChange={e => setReason(e.target.value)}/>
  </Modal>
}
