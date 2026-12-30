import { useEffect, useState } from 'react'
import { Segmented, Select } from 'antd'
import { BookOpen, CheckCircle2, FileText, GitCompare, ShieldCheck, Sparkles, XCircle } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { navigate } from '../app/router'
import { useRefresh } from '../app/refresh'
import { RuleCatalog } from '../features/fields/FieldDialogs'
import { EmptyState, Loading } from '../components/ui'
import { ReportRulesPanel } from '../features/reports/ReportRules'
import {
  getCatalog, getReportRuleDiff, listReports,
  type Catalog, type ReportSummary, type RuleDiffState,
} from '../lib/api'

function RuleDiffView() {
  const [reports, setReports] = useState<ReportSummary[]>()
  const [reportId, setReportId] = useState<number>()
  const [state, setState] = useState<{ id: number; diff: RuleDiffState } | undefined>()
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  useRefresh(() => setReload(value => value + 1))

  useEffect(() => {
    listReports().then(items => {
      setError('')
      setReports(items)
      setReportId(current => current && items.some(item => item.id === current) ? current : items[0]?.id)
    }).catch(failure => setError(failure instanceof Error ? failure.message : '报告列表加载失败'))
  }, [reload])

  useEffect(() => {
    if (!reportId) return
    let cancelled = false
    getReportRuleDiff(reportId).then(next => { if (!cancelled) { setState({ id: reportId, diff: next }); setError('') } })
      .catch(failure => { if (!cancelled) setError(failure instanceof Error ? failure.message : '规则版本差异加载失败') })
    return () => { cancelled = true }
  }, [reportId, reload])

  const diff = state && state.id === reportId ? state.diff : undefined

  if (error) return <p className="error" role="alert">{error}</p>
  if (!reports) return <Loading text="正在载入报告…"/>
  if (!reports.length) return <EmptyState icon={<FileText size={28}/>} title="还没有报告任务"
    action={<p className="muted">新建报告任务后可查看冻结规则快照与当前生效规则的差异</p>}/>
  const same = !!diff && !diff.diff.changed && !diff.preview.changedGrade && !diff.preview.changedStatus
  const added = diff?.diff.added ?? []
  const removed = diff?.diff.removed ?? []
  const unchanged = diff?.diff.unchanged ?? []
  function ruleLine(item: { id: number; name: string; effect: string }, note: string) {
    return <li key={item.id}><b>#{item.id} {item.name}</b><small>{note} · {item.effect}</small></li>
  }
  return <div className="rule-diff">
    <div className="rule-diff-head">
      <div className="report-form">
        <label htmlFor="rule-diff-report"><span className="label-text">选择报告</span>
          <Select id="rule-diff-report" value={reportId} onChange={setReportId}
            options={reports.map(item => ({ value: item.id, label: `#${item.id} ${item.name} · ${item.grade ? `${item.grade} 级` : '未定级'} · ${item.status}` }))}/></label>
      </div>
      <p className="muted">新建报告任务时会把当时生效的报告级规则冻结为快照，之后规则新增、停用或调整不会改动已有报告。这里对比该快照与当前生效规则的差异，并按当前规则预评估报告结论，只读预览，不改变报告现状</p>
    </div>
    {!diff ? <Loading text="正在计算差异…"/> : <>
      <div className="diff-summary">
        <div><span>冻结规则版本</span><strong>{diff.diff.frozenVersion}</strong></div>
        <div><span>当前生效版本</span><strong>{diff.diff.currentVersion}</strong></div>
        <div><span>报告冻结结论</span><strong>{diff.preview.grade ?? '–'} 级 · {diff.preview.status}</strong></div>
        <div><span>按当前规则预评估</span><strong>{diff.preview.grade ?? '–'} 级 · {diff.preview.status}</strong></div>
        <div><span>是否变化</span><strong>{same ? '无变化' : `${diff.preview.changedGrade ? '级别变化' : '级别未变'}，${diff.preview.changedStatus ? '状态变化' : '状态未变'}`}</strong></div>
      </div>
      {same ? <p className="muted">报告冻结快照与当前生效规则一致，按当前规则预评估无级别或状态变化</p> : <>
        <div className="diff-grid">
          <div className="diff-col" data-kind="added">
            <strong><Sparkles size={15}/>新增规则 {added.length}</strong>
            {added.length === 0 ? <p className="muted">无</p> : <ul>{added.map(item => ruleLine(item, '规则侧新增'))}</ul>}
          </div>
          <div className="diff-col" data-kind="removed">
            <strong><XCircle size={15}/>停用或变化 {removed.length}</strong>
            {removed.length === 0 ? <p className="muted">无</p> : <ul>{removed.map(item => ruleLine(item, '已停用或内容变化'))}</ul>}
          </div>
          <div className="diff-col" data-kind="unchanged">
            <strong><CheckCircle2 size={15}/>未变化 {unchanged.length}</strong>
            {unchanged.length === 0 ? <p className="muted">无</p> : <ul>{unchanged.map(item => ruleLine(item, '保持不变'))}</ul>}
          </div>
        </div>
        <p className="muted">{diff.note}</p>
      </>}
    </>}
  </div>
}

export function RulesPage({ tab = 'catalog' }: { tab?: string }) {
  const [catalog, setCatalog] = useState<Catalog>()
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  useRefresh(() => setReload(value => value + 1))
  useEffect(() => {
    getCatalog().then(next => { setError(''); setCatalog(next) })
      .catch(failure => setError(failure instanceof Error ? failure.message : '规则目录加载失败'))
  }, [reload])
  const ruleCount = catalog ? Object.values(catalog.rules).reduce((sum, options) => sum + options.length, 0)
    + Object.keys(catalog.fieldRules ?? {}).length + Object.keys(catalog.projectRules ?? {}).length : 0
  const label = tab === 'report-rules' ? '报告规则' : tab === 'diff' ? '版本与差异' : '规则目录'
  return <AppShell route={{ page: 'rules', tab }} crumbs={[{ label: '标准与规则', to: '/rules/catalog' }, { label }]}>
    <div className="page">
      <div className="page-head">
        <div><h1>标准与规则</h1></div>
        <div className="actions">
          <Segmented value={label} options={['规则目录', '报告规则', '版本与差异']}
            onChange={value => navigate(value === '规则目录' ? '/rules/catalog' : value === '报告规则' ? '/rules/report-rules' : '/rules/diff')}/>
        </div>
      </div>
      {tab === 'catalog' && (error ? <p className="error" role="alert">{error}</p> : !catalog ? <Loading text="正在载入规则目录…"/>
        : <section className="card rules-page">
          <div className="card-head">
            <h2><BookOpen size={18}/>规则目录</h2>
            <small>版本 {catalog.version} · 规则 {ruleCount} 条 · 标准字段 {Object.keys(catalog.fields ?? {}).length} 项</small>
          </div>
          <RuleCatalog catalog={catalog} hideVersion global/>
        </section>)}
      {tab === 'report-rules' && <section className="card rules-page">
        <div className="card-head">
          <h2><ShieldCheck size={18}/>报告规则</h2>
          <small>批准、停用与影响预评估只读展示，不改变已建报告快照</small>
        </div>
        <ReportRulesPanel/>
      </section>}
      {tab === 'diff' && <section className="card rules-page">
        <div className="card-head">
          <h2><GitCompare size={18}/>版本与差异</h2>
          <small>只读预评估，不改变报告结论</small>
        </div>
        <RuleDiffView/>
      </section>}
    </div>
  </AppShell>
}
