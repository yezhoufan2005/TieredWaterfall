import { useEffect, useState } from 'react'
import { Button, message } from 'antd'
import { ArrowRight, BookOpen, CheckCircle2, Circle, FilePlus2, FileSpreadsheet, Presentation, Upload } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useFeatures } from '../app/features'
import { navigate } from '../app/router'
import { ImportDialog } from '../Dialogs'
import { baseVersion, createTask, getCatalog, getEvaluation, getModel, listReports, listTasks, type Catalog, type EvaluationState, type Field, type ModelStatus, type ReportSummary, type TaskSummary } from '../api'
import { EvaluationSummaryCard } from '../evaluation'
import { samples } from '../samples'

const order = ['待确认', '待复核', '已匹配', '已复核'] as const
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

function flag(key: string) {
  try { return localStorage.getItem(key) === '1' } catch { return false }
}

function catalogMode(catalog: Catalog | undefined) {
  if (!catalog) return '正在检查标准目录'
  return `${baseVersion(catalog) === 'reference-v1' ? '仅内置参考' : catalog.version.startsWith('sl323-') ? '本地标准库' : '演示目录'}${Object.keys(catalog.projectRules ?? {}).length ? ` · 项目规则 ${Object.keys(catalog.projectRules ?? {}).length} 条` : ''}`
}

export function HomePage() {
  const features = useFeatures()
  const [tasks, setTasks] = useState<TaskSummary[]>()
  const [reports, setReports] = useState<ReportSummary[]>()
  const [catalog, setCatalog] = useState<Catalog>()
  const [model, setModel] = useState<ModelStatus>()
  const [evaluation, setEvaluation] = useState<EvaluationState>()
  const [error, setError] = useState('')
  const [importing, setImporting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [toast, context] = message.useMessage()

  useEffect(() => {
    let stopped = false
    Promise.all([
      listTasks().then(value => { if (!stopped) setTasks(value) }),
      listReports().then(value => { if (!stopped) setReports(value) }),
      getCatalog().then(value => { if (!stopped) setCatalog(value) }).catch(() => {}),
      getModel().then(value => { if (!stopped) setModel(value) }).catch(() => {}),
      getEvaluation().then(value => { if (!stopped) setEvaluation(value) }).catch(() => {}),
    ]).catch(failure => { if (!stopped) setError(failure instanceof Error ? failure.message : '概览加载失败') })
    return () => { stopped = true }
  }, [refresh])

  async function createSample() {
    setBusy(true)
    try {
      const task = await createTask(samples, '')
      navigate(`/fields/${task.id}?guide=0`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '样例创建失败')
    } finally {
      setBusy(false)
    }
  }

  async function importFields(fields: Field[], name: string, tendencies: boolean) {
    setBusy(true)
    try {
      const task = await createTask(fields, name, tendencies)
      navigate(`/fields/${task.id}`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '导入失败')
    } finally {
      setBusy(false)
    }
  }

  const loading = tasks === undefined || reports === undefined
  const statusCounts = (tasks ?? []).reduce<Record<string, number>>((sum, task) => {
    for (const [name, count] of Object.entries(task.statuses ?? {})) sum[name] = (sum[name] ?? 0) + count
    return sum
  }, {})
  const pendingFields = (statusCounts['待复核'] ?? 0) + (statusCounts['待确认'] ?? 0)
  const pendingReports = (reports ?? []).filter(item => ['待复核', '待确认'].includes(item.status)).length
  const reviewed = (statusCounts['已复核'] ?? 0) > 0
  const checklist = [
    { label: '导入样例或字段清单', done: (tasks?.length ?? 0) > 0, action: () => setImporting(true) },
    { label: '查看字段判定依据', done: flag('tw.home.viewed'), action: () => tasks?.[0] && navigate(`/fields/${tasks[0].id}`) },
    { label: '完成一次人工复核', done: reviewed, action: () => tasks?.[0] && navigate(`/fields/${tasks[0].id}`) },
    { label: '导出一份结果', done: flag('tw.home.exported'), action: () => tasks?.[0] && navigate(`/fields/${tasks[0].id}`) },
  ]
  const checklistVisible = !loading && checklist.some(item => !item.done)
  const empty = !loading && !tasks?.length && !reports?.length

  return <AppShell route={{ page: 'home' }} mode={catalogMode(catalog)}>
    {context}
    <div className="page home">
      <div className="page-head">
        <div>
          <h1>工作台</h1>
          <p className="muted">水利数据分类分级工作台 · 规则可解释、过程可复核、结果可导出</p>
        </div>
        <div className="page-head-meta">
          <span className={`status ${model?.configured ? 'status-ok' : ''}`} data-status={model?.configured ? '已匹配' : '待确认'}>
            {model?.configured ? `模型已配置 · ${model.model}` : '模型未配置 · 规则可用'}
          </span>
        </div>
      </div>
      {error && <p className="notice" role="alert">{error}</p>}
      {loading ? <div className="loading-card">正在载入本机任务与报告…</div> : empty ? <section className="empty-hero">
        <Presentation size={34}/>
        <h2>从一份字段清单或合成样例开始</h2>
        <p>系统会先用标准规则给出可解释的术语、分类路径和级别建议，再交由人工复核确认。所有数据只保存在本机。</p>
        <div className="empty-actions">
          <Button type="primary" icon={<Presentation size={15}/>} loading={busy} onClick={() => void createSample()}>使用样例开始</Button>
          <Button icon={<Upload size={15}/>} onClick={() => setImporting(true)}>导入字段清单</Button>
          {features.demoMode && <Button icon={<Presentation size={15}/>} onClick={() => navigate('/demo')}>了解演示模式</Button>}
        </div>
      </section> : <>
        <section className="metric-grid" aria-label="待处理事项">
          <div className="metric-card">
            <span className="metric-label">待复核字段</span>
            <strong className="metric-value">{statusCounts['待复核'] ?? 0}</strong>
            <small>需核对候选或确认最低参考</small>
          </div>
          <div className="metric-card">
            <span className="metric-label">待确认字段</span>
            <strong className="metric-value">{statusCounts['待确认'] ?? 0}</strong>
            <small>术语或判定依据不足</small>
          </div>
          <div className="metric-card">
            <span className="metric-label">待复核报告</span>
            <strong className="metric-value">{pendingReports}</strong>
            <small>报告上下文或字段待核对</small>
          </div>
          <div className="metric-card">
            <span className="metric-label">待处理合计</span>
            <strong className="metric-value">{pendingFields + pendingReports}</strong>
            <small>最近 30 条任务与报告</small>
          </div>
        </section>

        <section className="quick-grid" aria-label="快捷入口">
          <button type="button" className="quick-card" onClick={() => setImporting(true)}>
            <Upload size={19}/><span><b>导入字段清单</b><small>Excel 或 CSV，新建字段任务</small></span><ArrowRight size={16}/>
          </button>
          <button type="button" className="quick-card" onClick={() => navigate('/reports?create=1')}>
            <FilePlus2 size={19}/><span><b>创建报告</b><small>关联字段任务，生成报告级结论</small></span><ArrowRight size={16}/>
          </button>
          {features.demoMode && <button type="button" className="quick-card" onClick={() => navigate('/demo')}>
            <Presentation size={19}/><span><b>进入演示模式</b><small>合成样例与步骤引导</small></span><ArrowRight size={16}/>
          </button>}
          <button type="button" className="quick-card" onClick={() => navigate('/rules')}>
            <BookOpen size={19}/><span><b>查看规则与标准</b><small>标准字段、参考与项目规则</small></span><ArrowRight size={16}/>
          </button>
        </section>

        {checklistVisible && <section className="card checklist-card" aria-label="首次使用清单">
          <div className="card-head"><h2>首次使用清单</h2><small>完成全部步骤后自动收起</small></div>
          <div className="checklist">
            {checklist.map((item, index) => <button type="button" key={item.label} className={`checklist-item${item.done ? ' done' : ''}`}
              onClick={item.done ? undefined : item.action} disabled={item.done}>
              {item.done ? <CheckCircle2 size={18}/> : <Circle size={18}/>}
              <span>{index + 1}. {item.label}</span>
            </button>)}
          </div>
        </section>}

        <div className="home-columns">
          <section className="card" aria-label="最近字段任务">
            <div className="card-head"><h2>最近字段任务</h2><Button type="link" size="small" onClick={() => navigate('/fields')}>全部任务</Button></div>
            {tasks?.length ? <div className="recent-list">{tasks.slice(0, 5).map(task => <button type="button" className="recent-card" key={task.id}
              onClick={() => navigate(`/fields/${task.id}`)}>
              <span className="recent-icon"><FileSpreadsheet size={18}/></span>
              <span className="recent-body">
                <b>#{task.id} {task.name}</b>
                <small>{task.rows} 个字段 · {order.filter(name => task.statuses?.[name]).map(name => `${name} ${task.statuses[name]}`).join(' · ') || '暂无状态'}</small>
              </span>
              <span className="recent-time">{task.createdAt ? time.format(new Date(task.createdAt)) : ''}<ArrowRight size={15}/></span>
            </button>)}</div> : <p className="muted card-empty">还没有字段任务<Button type="link" onClick={() => setImporting(true)}>导入字段清单</Button></p>}
          </section>
          <section className="card" aria-label="最近报告">
            <div className="card-head"><h2>最近报告</h2><Button type="link" size="small" onClick={() => navigate('/reports')}>全部报告</Button></div>
            {reports?.length ? <div className="recent-list">{reports.slice(0, 5).map(report => <button type="button" className="recent-card" key={report.id}
              onClick={() => navigate(`/reports/${report.id}`)}>
              <span className="recent-icon"><FilePlus2 size={18}/></span>
              <span className="recent-body">
                <b>{report.name}</b>
                <small>{report.reportType || '未填写类型'} · {report.grade ? `${report.grade} 级 · ${report.gradeLevel}` : '未定级'} · {report.status}</small>
              </span>
              <span className="recent-time">{report.createdAt ? time.format(new Date(report.createdAt)) : ''}<ArrowRight size={15}/></span>
            </button>)}</div> : <p className="muted card-empty">还没有报告任务<Button type="link" onClick={() => navigate('/reports?create=1')}>创建报告</Button></p>}
          </section>
        </div>
        {features.evaluationCenter && evaluation?.available && <EvaluationSummaryCard evaluation={evaluation}/>}
      </>}
    </div>
    {importing && <ImportDialog busy={busy} close={() => { if (busy) return; setImporting(false); setRefresh(value => value + 1) }}
      load={(fields, name, tendencies) => { void importFields(fields, name, tendencies) }}/>}
  </AppShell>
}
