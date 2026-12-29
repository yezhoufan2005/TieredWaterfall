import { useEffect, useState } from 'react'
import { Button, Input, InputNumber, Modal, Segmented, Switch } from 'antd'
import { CheckCheck, Send } from 'lucide-react'
import {
  adoptReportCandidate, getReportModel, reportModelCalls, reportModelOutbound, runReportModel, saveSettings,
  type ModelSettings, type Report, type ReportCallRecord, type ReportModelState,
} from '../api'
import { count, Elapsed, stamp } from './shared'

export function ReportAssistDialog({ report, busy, close, adopt }: {
  report: Report
  busy: boolean
  close: () => void
  adopt: (candidateIndex: number, reason: string) => Promise<void>
}) {
  const [model, setModel] = useState<ReportModelState>()
  const [settings, setSettings] = useState<ModelSettings>()
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)
  const [startedAt, setStartedAt] = useState<string>()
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
    setStartedAt(new Date().toISOString())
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
      {running && <small aria-live="polite">已用 <Elapsed start={startedAt} active/>，完成后自动刷新</small>}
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

export { adoptReportCandidate }
