import { useEffect, useState } from 'react'
import { Button, Input, Modal, Select } from 'antd'
import {
  createReportRule, disableReportRule, listReportRules, previewReportRule,
  type ReportRule, type RuleImpact,
} from '../api'
import { ruleEffects, ruleFactors } from './shared'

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

// 报告级项目规则管理面板：规则与标准中心和报告工作台共用
export function ReportRulesPanel() {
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
  return <>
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
  </>
}

export function RulesDialog({ close }: { close: () => void }) {
  return <Modal open title="报告级项目规则" width={780} onCancel={close}
    footer={<Button onClick={close}>关闭</Button>}>
    <ReportRulesPanel/>
  </Modal>
}
