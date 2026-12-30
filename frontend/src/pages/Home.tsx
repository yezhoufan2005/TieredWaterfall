import { useEffect, useState } from 'react'
import { Button, message } from 'antd'
import { ArrowRight, BookOpen, CheckCircle2, Circle, FilePlus2, FileSpreadsheet, FileText, Presentation, Upload, X } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useFeatures } from '../app/features'
import { useRefresh } from '../app/refresh'
import { navigate } from '../app/router'
import { createTask, getEvaluation, listReports, listTasks, type EvaluationState, type ReportSummary, type TaskSummary } from '../lib/api'
import { EvaluationSummaryCard } from '../features/evaluation/EvaluationPanels'
import { EmptyState, Loading } from '../components/ui'
import { samples } from '../lib/samples'
import { dateTime as time } from '../lib/format'

const order = ['待确认', '待复核', '已匹配', '已复核'] as const

function flag(key: string) {
  try { return localStorage.getItem(key) === '1' } catch { return false }
}

export function HomePage() {
  const features = useFeatures()
  const [tasks, setTasks] = useState<TaskSummary[]>()
  const [reports, setReports] = useState<ReportSummary[]>()
  const [evaluation, setEvaluation] = useState<EvaluationState>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [dismissed, setDismissed] = useState(() => flag('tw.home.checklist.dismissed'))
  const [toast, context] = message.useMessage()

  useRefresh(() => setRefresh(value => value + 1))

  useEffect(() => {
    let stopped = false
    Promise.all([
      listTasks().then(value => { if (!stopped) setTasks(value) }),
      listReports().then(value => { if (!stopped) setReports(value) }),
      getEvaluation().then(value => { if (!stopped) setEvaluation(value) }).catch(() => {}),
    ]).then(() => { if (!stopped) setError('') })
      .catch(failure => { if (!stopped) setError(failure instanceof Error ? failure.message : '概览加载失败') })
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

  const loading = !error && (tasks === undefined || reports === undefined)
  const statusCounts = (tasks ?? []).reduce<Record<string, number>>((sum, task) => {
    for (const [name, count] of Object.entries(task.statuses ?? {})) sum[name] = (sum[name] ?? 0) + count
    return sum
  }, {})
  const pendingFields = (statusCounts['待复核'] ?? 0) + (statusCounts['待确认'] ?? 0)
  const pendingReports = (reports ?? []).filter(item => ['待复核', '待确认'].includes(item.status)).length
  const reviewed = (statusCounts['已复核'] ?? 0) > 0
  // 复核步骤优先指向仍有待处理字段的任务，查看/导出步骤指向最近任务
  const pendingTask = (tasks ?? []).find(task => (task.statuses?.['待复核'] ?? 0) + (task.statuses?.['待确认'] ?? 0) > 0) ?? tasks?.[0]
  const latestTask = tasks?.[0]
  const checklist = [
    { label: '导入样例或字段清单', done: (tasks?.length ?? 0) > 0, action: () => navigate('/fields?import=1') },
    { label: '查看字段判定依据', done: flag('tw.home.viewed'), action: () => latestTask && navigate(`/fields/${latestTask.id}`) },
    { label: '完成一次人工复核', done: reviewed, action: () => pendingTask && navigate(`/fields/${pendingTask.id}`) },
    { label: '导出一份结果', done: flag('tw.home.exported'), action: () => latestTask && navigate(`/fields/${latestTask.id}`) },
  ]
  function dismissChecklist() {
    setDismissed(true)
    try { localStorage.setItem('tw.home.checklist.dismissed', '1') } catch { /* 浏览器禁用存储时忽略 */ }
  }
  const checklistVisible = !loading && !dismissed && (tasks?.length ?? 0) > 0 && checklist.some(item => !item.done)
  const empty = !loading && !tasks?.length && !reports?.length

  return <AppShell route={{ page: 'home' }}>
    {context}
    <div className="page home">
      <div className="page-head">
        <div>
          <h1>工作台</h1>
        </div>
      </div>
      {error ? <EmptyState icon={<Presentation size={28}/>} title={`概览加载失败：${error}`}
        action={<Button onClick={() => setRefresh(value => value + 1)}>重试</Button>}/> : loading ? <Loading text="正在载入本机任务与报告…"/> : empty ? <section className="empty-hero">
        <Presentation size={34}/>
        <h2>从一份字段清单或合成样例开始</h2>
        <p>系统会先用标准规则给出可解释的术语、分类路径和级别建议，再交由人工复核确认。所有数据只保存在本机</p>
        <div className="empty-actions">
          <Button type="primary" icon={<Presentation size={15}/>} loading={busy} onClick={() => void createSample()}>使用样例开始</Button>
          <Button icon={<Upload size={15}/>} onClick={() => navigate('/fields?import=1')}>导入字段</Button>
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
          <button type="button" className="quick-card" onClick={() => navigate('/fields?import=1')}>
            <Upload size={19}/><span><b>导入字段</b><small>Excel 或 CSV，新建字段任务</small></span><ArrowRight size={16}/>
          </button>
          <button type="button" className="quick-card" onClick={() => navigate('/reports?create=1')}>
            <FilePlus2 size={19}/><span><b>新建报告任务</b><small>引用字段任务，生成报告级结论</small></span><ArrowRight size={16}/>
          </button>
          <button type="button" className="quick-card" onClick={() => navigate('/rules/catalog')}>
            <BookOpen size={19}/><span><b>查看规则与标准</b><small>标准字段、参考与项目规则</small></span><ArrowRight size={16}/>
          </button>
        </section>

        {checklistVisible && <section className="card checklist-card" aria-label="首次使用清单">
          <div className="card-head">
            <h2>首次使用清单</h2>
            <small>完成全部步骤后自动收起</small>
            <Button type="text" size="small" className="checklist-close" aria-label="关闭首次使用清单" icon={<X size={15}/>} onClick={dismissChecklist}/>
          </div>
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
            <div className="card-head"><h2>最近字段任务</h2><Button type="link" size="small" onClick={() => navigate('/fields')}>全部字段任务</Button></div>
            {tasks?.length ? <div className="recent-list">{tasks.slice(0, 5).map(task => <button type="button" className="recent-card" key={task.id}
              onClick={() => navigate(`/fields/${task.id}`)}>
              <span className="recent-icon"><FileSpreadsheet size={18}/></span>
              <span className="recent-body">
                <b>#{task.id} {task.name}</b>
                <small>{task.rows} 个字段 · {order.filter(name => task.statuses?.[name]).map(name => `${name} ${task.statuses[name]}`).join(' · ') || '暂无状态'}</small>
              </span>
              <span className="recent-time">{task.createdAt ? time.format(new Date(task.createdAt)) : ''}<ArrowRight size={15}/></span>
            </button>)}</div> : <p className="muted card-empty">还没有字段任务<Button type="link" onClick={() => navigate('/fields?import=1')}>导入字段</Button></p>}
          </section>
          <section className="card" aria-label="最近报告任务">
            <div className="card-head"><h2>最近报告任务</h2><Button type="link" size="small" onClick={() => navigate('/reports')}>全部报告任务</Button></div>
            {reports?.length ? <div className="recent-list">{reports.slice(0, 5).map(report => <button type="button" className="recent-card" key={report.id}
              onClick={() => navigate(`/reports/${report.id}`)}>
              <span className="recent-icon"><FileText size={18}/></span>
              <span className="recent-body">
                <b>{report.name}</b>
                <small>{report.reportType || '未填写类型'} · {report.grade ? `${report.grade} 级 · ${report.gradeLevel}` : '未定级'} · {report.status}</small>
              </span>
              <span className="recent-time">{report.createdAt ? time.format(new Date(report.createdAt)) : ''}<ArrowRight size={15}/></span>
            </button>)}</div> : <p className="muted card-empty">还没有报告任务<Button type="link" onClick={() => navigate('/reports?create=1')}>新建报告任务</Button></p>}
          </section>
        </div>
        {features.evaluationCenter && evaluation?.available && <EvaluationSummaryCard evaluation={evaluation}/>}
      </>}
    </div>
  </AppShell>
}
