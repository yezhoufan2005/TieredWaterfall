import { useEffect, useState } from 'react'
import { Segmented, Select } from 'antd'
import { BookOpen, GitCompare, ShieldCheck } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { RuleCatalog } from '../Dialogs'
import { ReportRulesPanel } from '../reports/ReportRules'
import {
  baseVersion, getCatalog, getReportRuleDiff, listReports,
  type Catalog, type ReportSummary, type RuleDiffState,
} from '../api'

function RuleDiffView() {
  const [reports, setReports] = useState<ReportSummary[]>()
  const [reportId, setReportId] = useState<number>()
  const [diff, setDiff] = useState<RuleDiffState>()
  const [error, setError] = useState('')

  useEffect(() => {
    listReports().then(items => {
      setReports(items)
      setReportId(items[0]?.id)
    }).catch(failure => setError(failure instanceof Error ? failure.message : '报告列表加载失败'))
  }, [])

  useEffect(() => {
    if (!reportId) return
    let cancelled = false
    getReportRuleDiff(reportId).then(next => { if (!cancelled) { setDiff(next); setError('') } })
      .catch(failure => { if (!cancelled) setError(failure instanceof Error ? failure.message : '规则版本差异加载失败') })
    return () => { cancelled = true }
  }, [reportId])

  if (error) return <p className="error" role="alert">{error}</p>
  if (!reports) return <p className="muted">正在载入报告…</p>
  if (!reports.length) return <p className="muted">还没有报告任务，创建报告后可查看冻结规则快照与当前生效规则的差异</p>
  const same = !!diff && !diff.diff.changed && !diff.preview.changedGrade && !diff.preview.changedStatus
  return <div className="rule-diff">
    <label htmlFor="rule-diff-report">选择报告</label>
    <Select id="rule-diff-report" value={reportId} onChange={setReportId} style={{maxWidth: 420}}
      options={reports.map(item => ({ value: item.id, label: `#${item.id} ${item.name} · ${item.grade ? `${item.grade} 级` : '未定级'} · ${item.status}` }))}/>
    {!diff ? <p className="muted">正在计算差异…</p> : <>
      <p className="source">冻结规则版本 {diff.diff.frozenVersion} · 当前生效规则版本 {diff.diff.currentVersion}</p>
      {same ? <p className="muted">报告冻结快照与当前生效规则一致，按当前规则预评估无级别或状态变化</p> : <>
        <div className="diff-grid">
          <div className="diff-col" data-kind="added">
            <strong>新增规则 {(diff.diff.added ?? []).length}</strong>
            {(diff.diff.added ?? []).length === 0 ? <p className="muted">无</p> :
              (diff.diff.added ?? []).map(item => <p key={item.id}>#{item.id} {item.name}（{item.effect}）</p>)}
          </div>
          <div className="diff-col" data-kind="removed">
            <strong>停用或变化 {(diff.diff.removed ?? []).length}</strong>
            {(diff.diff.removed ?? []).length === 0 ? <p className="muted">无</p> :
              (diff.diff.removed ?? []).map(item => <p key={item.id}>#{item.id} {item.name}（{item.effect}）</p>)}
          </div>
          <div className="diff-col" data-kind="unchanged">
            <strong>未变化 {(diff.diff.unchanged ?? []).length}</strong>
            {(diff.diff.unchanged ?? []).length === 0 ? <p className="muted">无</p> :
              (diff.diff.unchanged ?? []).map(item => <p key={item.id}>#{item.id} {item.name}（{item.effect}）</p>)}
          </div>
        </div>
        <div className="entry">
          <strong>按当前生效规则预评估：{diff.preview.grade ?? '–'} 级 · {diff.preview.status}</strong>
          <p>级别{diff.preview.changedGrade ? '变化' : '未变化'}，状态{diff.preview.changedStatus ? '变化' : '未变化'}</p>
          <p className="muted">{diff.note}</p>
        </div>
      </>}
    </>}
  </div>
}

export function RulesPage() {
  const [catalog, setCatalog] = useState<Catalog>()
  const [error, setError] = useState('')
  const [view, setView] = useState<'规则目录' | '报告规则' | '版本与差异'>('规则目录')
  useEffect(() => {
    getCatalog().then(setCatalog).catch(failure => setError(failure instanceof Error ? failure.message : '规则目录加载失败'))
  }, [])
  const mode = catalog ? (baseVersion(catalog) === 'reference-v1' ? '仅内置参考' : catalog.version.startsWith('sl323-') ? '本地标准库' : '演示目录') : undefined
  const ruleCount = catalog ? Object.values(catalog.rules).reduce((sum, options) => sum + options.length, 0)
    + Object.keys(catalog.fieldRules ?? {}).length + Object.keys(catalog.projectRules ?? {}).length : 0
  return <AppShell route={{ page: 'rules' }} mode={mode}>
    <div className="page">
      <div className="page-head">
        <div><h1>标准与规则</h1><p className="muted">查看标准字段、最低参考、规则候选和本项目批准的项目规则；管理报告级规则并查看版本差异</p></div>
      </div>
      <div className="rules-switch">
        <Segmented options={['规则目录', '报告规则', '版本与差异']} value={view} onChange={value => setView(value as typeof view)}/>
      </div>
      {view === '规则目录' && (error ? <p className="error" role="alert">{error}</p> : !catalog ? <div className="loading-card">正在载入规则目录…</div>
        : <section className="card rules-page">
          <div className="card-head">
            <h2><BookOpen size={18}/>规则目录</h2>
            <small>版本 {catalog.version} · 规则 {ruleCount} 条 · 标准字段 {Object.keys(catalog.fields ?? {}).length} 项</small>
          </div>
          <p className="muted">标准字段和规则来自本地标准资料，项目规则由人工批准后生效；规则只提供判定依据，人工复核结论单独记录</p>
          <RuleCatalog catalog={catalog} hideVersion/>
        </section>)}
      {view === '报告规则' && <section className="card rules-page">
        <div className="card-head">
          <h2><ShieldCheck size={18}/>报告规则</h2>
          <small>批准、停用与影响预评估只读展示，不改变已建报告快照</small>
        </div>
        <ReportRulesPanel/>
      </section>}
      {view === '版本与差异' && <section className="card rules-page">
        <div className="card-head">
          <h2><GitCompare size={18}/>版本与差异</h2>
          <small>只读预评估，不改变报告结论</small>
        </div>
        <RuleDiffView/>
      </section>}
    </div>
  </AppShell>
}
