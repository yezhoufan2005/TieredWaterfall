import { useEffect, useState } from 'react'
import { FileText, History } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { navigate } from '../app/router'
import { listReports, listTasks, type ReportSummary, type TaskSummary } from '../api'

const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

export function HistoryPage() {
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [reports, setReports] = useState<ReportSummary[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([listTasks(100), listReports()]).then(([taskItems, reportItems]) => {
      setTasks(taskItems)
      setReports(reportItems)
    }).catch(failure => setError(failure instanceof Error ? failure.message : '历史加载失败'))
      .finally(() => setLoading(false))
  }, [])

  return <AppShell route={{ page: 'history' }}>
    <div className="page">
      <div className="page-head">
        <div><h1>任务历史</h1><p className="muted">字段任务与报告任务保存在本机数据库，刷新或重启后仍可回看</p></div>
      </div>
      {error ? <p className="error" role="alert">{error}</p> : loading ? <div className="loading-card">正在载入任务历史…</div> : <>
        <section className="card">
          <div className="card-head"><h2><History size={18}/>字段任务</h2><small>共 {tasks.length} 条</small></div>
          {!tasks.length ? <div className="empty-state"><p>还没有字段任务</p></div> : <div className="table-wrap">
            <table className="records" aria-label="历史字段任务">
              <thead><tr><th>任务</th><th>字段与状态</th><th>目录版本</th><th>创建时间</th><th></th></tr></thead>
              <tbody>{tasks.map(task => <tr key={task.id}>
                <td><b>#{task.id} {task.name}</b></td>
                <td>{task.rows} 个 · {Object.entries(task.statuses ?? {}).map(([name, count]) => `${name} ${count}`).join(' · ') || '暂无'}</td>
                <td><small className="code">{task.catalogVersion}</small></td>
                <td><small>{task.createdAt ? time.format(new Date(task.createdAt)) : '未记录'}</small></td>
                <td><a href={`/fields/${task.id}`} onClick={event => { event.preventDefault(); navigate(`/fields/${task.id}`) }}>打开</a></td>
              </tr>)}</tbody>
            </table>
          </div>}
        </section>
        <section className="card">
          <div className="card-head"><h2><FileText size={18}/>报告任务</h2><small>共 {reports.length} 条</small></div>
          {!reports.length ? <div className="empty-state"><p>还没有报告任务</p></div> : <div className="table-wrap">
            <table className="records" aria-label="历史报告任务">
              <thead><tr><th>报告</th><th>类型与级别</th><th>状态</th><th>创建时间</th><th></th></tr></thead>
              <tbody>{reports.map(report => <tr key={report.id}>
                <td><b>{report.name}</b><br/><small>{report.path || '未形成主路径'}</small></td>
                <td>{report.reportType || '未填写'} · {report.grade ? `${report.grade} 级 ${report.gradeLevel}` : '未定级'}</td>
                <td><span className="status" data-status={report.status}>{report.status}</span></td>
                <td><small>{report.createdAt ? time.format(new Date(report.createdAt)) : '未记录'}</small></td>
                <td><a href={`/reports/${report.id}`} onClick={event => { event.preventDefault(); navigate(`/reports/${report.id}`) }}>打开</a></td>
              </tr>)}</tbody>
            </table>
          </div>}
        </section>
      </>}
    </div>
  </AppShell>
}
