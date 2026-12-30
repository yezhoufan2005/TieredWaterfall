import { useEffect, useState } from 'react'
import { AppShell } from './app/AppShell'
import { useRefresh } from './app/refresh'
import { navigate } from './app/router'
import { Button, Checkbox, DatePicker, Pagination, Popconfirm, Select, message } from 'antd'
import { Bot, Download, FilePlus2, FileText, Lightbulb, Sparkles, Trash2 } from 'lucide-react'
import {
  adoptReportCandidate, createReport, deleteReport, getReport, getReportRuleDiff, listReports,
  retryReportParseJob, reviewReport, updateReportMetadata, uploadReportDocument,
  type Report, type ReportSummary, type RuleDiffState,
} from './api'
import { ContextDialog, CreateReportDialog, ExportReportDialog, ReviewDialog } from './reports/ReportDialogs'
import { ReportAssistDialog } from './reports/ReportAssist'
import { ReportDetail, ReportSource } from './reports/ReportDetail'
import { ReportGuide, reportGuideSteps } from './reports/ReportGuide'
import type { ReportDialog } from './reports/shared'
import { samples } from './samples'
import { compileSearch, searchCells } from './search'
import { EmptyState, Loading, SearchInput } from './ui'

const statusOrder = ['待复核', '待确认', '已匹配', '已复核'] as const
type StatusFilter = '全部状态' | (typeof statusOrder)[number]
type RangeValue = React.ComponentProps<typeof DatePicker.RangePicker>['value']
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

// 报告任务列表：与字段任务列表共用工具栏、表格与筛选样式，点击行进入报告工作台
export function Reports() {
  const [reports, setReports] = useState<ReportSummary[]>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<ReportDialog | 'sample' | undefined>(() => new URLSearchParams(location.search).get('create') === '1' ? 'create' : undefined)
  // 旧链接 /reports?task=编号 新建报告时预选该字段任务
  const [presetTask] = useState<number | undefined>(() => {
    const value = Number(new URLSearchParams(location.search).get('task'))
    return Number.isInteger(value) && value > 0 ? value : undefined
  })
  const closeCreate = () => {
    setDialog(undefined)
    if (presetTask !== undefined) history.replaceState(null, '', '/reports')
  }
  const [checked, setChecked] = useState<number[]>([])
  const [deleting, setDeleting] = useState(false)
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('全部状态')
  const [typeFilter, setTypeFilter] = useState('全部类型')
  const [timeFilter, setTimeFilter] = useState<RangeValue>(null)
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [toast, context] = message.useMessage()

  function reload() {
    listReports().then(items => {
      setError('')
      setReports(items)
      setChecked(current => current.filter(id => items.some(item => item.id === id)))
    }).catch(e => setError(e instanceof Error ? e.message : '报告加载失败'))
  }
  useRefresh(reload)
  useEffect(reload, [])

  async function removeReports(ids: number[]) {
    if (!ids.length) return
    setDeleting(true)
    const results = await Promise.allSettled(ids.map(id => deleteReport(id)))
    const failed = results.filter((item): item is PromiseRejectedResult => item.status === 'rejected')
    setChecked(current => current.filter(id => !ids.includes(id)))
    reload()
    if (failed.length) {
      toast.error(`删除失败 ${failed.length} 个：${failed[0].reason instanceof Error ? failed[0].reason.message : '请求失败'}`)
    } else {
      toast.success(ids.length > 1 ? `已删除 ${ids.length} 个报告任务` : '已删除报告任务')
    }
    setDeleting(false)
  }

  const types = Array.from(new Set((reports ?? []).map(item => item.reportType).filter(Boolean))) as string[]
  const matcher = compileSearch(query)
  const rangeStart = timeFilter?.[0]?.startOf('day').valueOf()
  const rangeEnd = timeFilter?.[1]?.endOf('day').valueOf()
  const visible = (reports ?? []).filter(item => {
    if (statusFilter !== '全部状态' && item.status !== statusFilter) return false
    if (typeFilter !== '全部类型' && (item.reportType || '未填写') !== typeFilter) return false
    if (rangeStart !== undefined && rangeEnd !== undefined && item.createdAt) {
      const created = new Date(item.createdAt).getTime()
      if (created < rangeStart || created > rangeEnd) return false
    }
    return !matcher || matcher(searchCells(`#${item.id}`, item.name, item.reportType, item.path, item.status))
  })
  const pages = Math.max(1, Math.ceil(visible.length / pageSize))
  const current = Math.min(page, pages)
  const paged = visible.slice((current - 1) * pageSize, current * pageSize)
  const visibleIds = paged.map(item => item.id)
  const allChecked = visibleIds.length > 0 && visibleIds.every(id => checked.includes(id))
  const someChecked = !allChecked && visibleIds.some(id => checked.includes(id))
  function toggleAll(next: boolean) {
    setChecked(current => next
      ? Array.from(new Set([...current, ...visibleIds]))
      : current.filter(id => !visibleIds.includes(id)))
  }
  function toggleOne(id: number, next: boolean) {
    setChecked(current => next ? [...current, id] : current.filter(item => item !== id))
  }

  return <AppShell route={{ page: 'reports' }}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>报告任务</h1></div>
        <div className="actions">
          {checked.length > 0 && <Popconfirm title={`删除所选的 ${checked.length} 个报告任务？`} description="报告及解析记录将一并删除，不可恢复"
            okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => void removeReports(checked)}>
            <Button danger loading={deleting} icon={<Trash2 size={15}/>}>删除所选（{checked.length}）</Button>
          </Popconfirm>}
          <Button icon={<Sparkles size={15}/>} onClick={() => setDialog('sample')}>使用样例</Button>
          <Button type="primary" icon={<FilePlus2 size={15}/>} onClick={() => setDialog('create')}>新建报告任务</Button>
        </div>
      </div>
      <section className="card list-card">
        <div className="toolbar listing-toolbar">
          <div className="toolbar-filters">
            <Select className="filter-select" aria-label="按状态筛选" value={statusFilter} onChange={value => { setStatusFilter(value); setPage(1) }}
              options={['全部状态', ...statusOrder].map(name => ({ value: name, label: name }))}/>
            <Select className="filter-select" aria-label="按类型筛选" value={typeFilter} onChange={value => { setTypeFilter(value); setPage(1) }}
              options={['全部类型', ...types, ...((reports ?? []).some(item => !item.reportType) ? ['未填写'] : [])].map(name => ({ value: name, label: name }))}/>
            <DatePicker.RangePicker className="filter-range" aria-label="按创建时间范围筛选" value={timeFilter}
              placeholder={['开始日期', '结束日期']} onChange={value => { setTimeFilter(value); setPage(1) }}/>
          </div>
          <SearchInput className="toolbar-search" label="搜索报告" placeholder="报告名称、类型或路径"
            value={query} onChange={value => { setQuery(value); setPage(1) }}/>
        </div>
        {error ? <p className="error" role="alert">{error}</p> : !reports ? <Loading text="正在载入报告任务…"/>
          : !visible.length ? <EmptyState icon={<FileText size={28}/>} title={reports.length ? '没有符合条件的报告' : '还没有报告任务'}
            action={!reports.length
              ? <Button type="primary" icon={<FilePlus2 size={15}/>} onClick={() => setDialog('create')}>新建报告任务</Button>
              : <Button onClick={() => { setStatusFilter('全部状态'); setTypeFilter('全部类型'); setTimeFilter(null); setQuery(''); setPage(1) }}>清除筛选</Button>}/>
          : <>
            <div className="table-wrap">
              <div className="table-head">
                <table className="records tasks-table report-table" aria-label="报告任务列表表头">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-type"/><col className="col-grade"/><col className="col-version"/><col className="col-state"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <thead><tr>
                    <th className="select-cell"><Checkbox aria-label="选择本页报告" checked={allChecked} indeterminate={someChecked}
                      disabled={!visibleIds.length} onChange={e => toggleAll(e.target.checked)}/></th>
                    <th>报告</th><th>类型</th><th>级别</th><th>版本</th><th>状态</th><th>创建时间</th><th></th>
                  </tr></thead>
                </table>
              </div>
              <div className="table-body">
                <table className="records tasks-table report-table" aria-label="报告任务列表">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-type"/><col className="col-grade"/><col className="col-version"/><col className="col-state"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <tbody>{paged.map(item => <tr key={item.id} aria-selected={checked.includes(item.id)} onClick={() => navigate(`/reports/${item.id}`)}>
                    <td className="select-cell" onClick={event => event.stopPropagation()}>
                      <Checkbox aria-label={`选择报告 ${item.name}`} checked={checked.includes(item.id)}
                        onChange={e => toggleOne(item.id, e.target.checked)}/>
                    </td>
                    <td><b>#{item.id} {item.name}</b><span className="muted report-path">{item.path || '未形成主路径'}</span></td>
                    <td>{item.reportType || '–'}</td>
                    <td>{item.grade ? `${item.grade} 级` : '–'}</td>
                    <td><span className="report-version">v{item.version}</span>{item.pendingRows > 0 && <small className="report-pending">待核对 {item.pendingRows} 项</small>}</td>
                    <td><span className="status" data-status={item.status}>{item.status}</span></td>
                    <td><small>{item.createdAt ? time.format(new Date(item.createdAt)) : '未记录'}</small></td>
                    <td onClick={event => event.stopPropagation()}>
                      <Popconfirm title="删除该报告任务？" description="报告及解析记录将一并删除，不可恢复" okText="删除" cancelText="取消"
                        okButtonProps={{ danger: true }} onConfirm={() => void removeReports([item.id])}>
                        <Button size="small" danger type="text" icon={<Trash2 size={14}/>} aria-label={`删除报告 #${item.id}`}>删除</Button>
                      </Popconfirm>
                    </td>
                  </tr>)}</tbody>
                </table>
              </div>
            </div>
            <div className="catalog-tools list-footer">
              <small>共 {visible.length} 条</small>
              <Pagination showSizeChanger pageSizeOptions={[10, 20, 50]} pageSize={pageSize} current={current}
                total={visible.length} onChange={(next, size) => { setPage(size !== pageSize ? 1 : next); setPageSize(size) }}/>
            </div>
          </>}
      </section>
    </div>
    {(dialog === 'create' || dialog === 'sample') && <CreateReportDialog busy={busy} sample={dialog === 'sample'}
      taskId={dialog === 'create' ? presetTask : undefined}
      close={closeCreate}
      save={(name, selectedTask, meta, templateId, sample) => {
        setBusy(true)
        const body = sample
          ? { name, fields: samples, metadata: meta, templateId, demo: true, tendencies: false }
          : { name, taskId: selectedTask, metadata: meta, templateId, demo: false, tendencies: false }
        createReport(body)
          .then(created => { setDialog(undefined); navigate(`/reports/${created.id}${sample ? '?guide=0' : ''}`) })
          .catch(e => toast.error(e instanceof Error ? e.message : '新建报告任务失败'))
          .finally(() => setBusy(false))
      }}/>}
  </AppShell>
}

// 报告工作台：与字段工作台对齐，全页展示报告结论、依据、原文和复核记录
export function ReportWorkbenchPage({ reportId }: { reportId: number }) {
  const [report, setReport] = useState<Report>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [dialog, setDialog] = useState<ReportDialog>()
  const [ruleDiff, setRuleDiff] = useState<RuleDiffState>()
  const [guide, setGuide] = useState<number | null>(() => {
    const step = new URLSearchParams(location.search).get('guide')
    return step === null ? null : Math.min(reportGuideSteps.length - 1, Math.max(0, Number(step) || 0))
  })
  const [toast, context] = message.useMessage()

  function reload() {
    getReport(reportId).then(value => { setError(''); setReport(value) }).catch(e => setError(e instanceof Error ? e.message : '报告加载失败'))
  }
  useRefresh(reload)
  useEffect(() => {
    let cancelled = false
    getReport(reportId).then(value => { if (!cancelled) setReport(value) })
      .catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : '报告加载失败') })
    return () => { cancelled = true }
  }, [reportId])

  useEffect(() => {
    if (!report) return
    const params = new URLSearchParams()
    if (guide !== null && report.demo) params.set('guide', String(guide))
    const query = params.toString()
    history.replaceState(null, '', `/reports/${report.id}${query ? `?${query}` : ''}`)
  }, [report, guide])

  const reportVersion = report?.version
  useEffect(() => {
    if (!report) return
    let cancelled = false
    getReportRuleDiff(report.id).then(next => { if (!cancelled) setRuleDiff(next) })
      .catch(() => { if (!cancelled) setRuleDiff(undefined) })
    return () => { cancelled = true }
  }, [report?.id, reportVersion]) // eslint-disable-line react-hooks/exhaustive-deps

  const parsingJobs = (report?.parseJobs ?? []).filter(job => job.status === '排队中' || job.status === '解析中')
  const parsing = parsingJobs.length > 0
  useEffect(() => {
    if (!report || !parsing) return
    let cancelled = false
    const timer = setInterval(async () => {
      try {
        const next = await getReport(report.id)
        if (cancelled) return
        setReport(current => current?.id === next.id ? next : current)
        const active = (next.parseJobs ?? []).some(job => job.status === '排队中' || job.status === '解析中')
        if (!active) {
          const latest = (next.parseJobs ?? []).slice(0, 5)
          const failed = latest.filter(job => job.status === '已中断' || job.status === '失败')
          if (failed.length) toast.warning(`解析未完成：${failed[0].filename} · ${failed[0].message || failed[0].status}`)
          else toast.success('报告解析已完成，可在详情中查看章节与表格')
        }
      } catch {
        // 轮询失败时保留当前状态，下一次继续刷新
      }
    }, 1000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [report?.id, parsing]) // eslint-disable-line react-hooks/exhaustive-deps

  async function uploadDocument(file: File | undefined) {
    if (!file || !report) return
    setUploading(true)
    try {
      const updated = await uploadReportDocument(report.id, file)
      setReport(updated)
      toast.success('报告文件已加入后台解析，可离开页面继续操作')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '报告文件解析失败')
    } finally {
      setUploading(false)
    }
  }

  async function retryJob(jobId: number) {
    if (!report) return
    setBusy(true)
    try {
      const updated = await retryReportParseJob(report.id, jobId)
      setReport(updated)
      toast.success('解析任务已重新加入后台执行')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '重试解析失败')
    } finally {
      setBusy(false)
    }
  }

  async function submit(action: () => Promise<void>) {
    setBusy(true)
    try { await action(); setDialog(undefined) } catch (e) {
      toast.error(e instanceof Error ? e.message : '请求失败')
    } finally {
      setBusy(false)
    }
  }

  const crumbs = report
    ? [{ label: '报告任务', to: '/reports' }, { label: report.metadata.title || report.name }]
    : [{ label: '报告任务', to: '/reports' }, { label: `#${reportId}` }]

  if (error) return <AppShell route={{ page: 'report', id: reportId }} crumbs={crumbs}>
    <div className="page"><div role="alert">
      <EmptyState icon={<FileText size={28}/>} title={`报告加载失败：${error}`}
        action={<Button onClick={() => navigate('/reports')}>返回报告任务</Button>}/>
    </div></div>
  </AppShell>
  if (!report) return <AppShell route={{ page: 'report', id: reportId }} crumbs={crumbs}>
    <Loading text="正在载入报告…" className="page-loading"/>
  </AppShell>

  return <AppShell route={{ page: 'report', id: report.id }} crumbs={crumbs}>
    {context}
    <div className="page workbench report-page">
      <div className="task">
        <div className="task-label"><h1>{report.metadata.title}</h1><span className="muted">#{report.id} {report.name} · v{report.version}</span></div>
        <div className="actions">
          {report.demo && <Button icon={<Lightbulb size={15}/>} onClick={() => setGuide(current => current ?? 0)}>演示引导</Button>}
          <Button icon={<Bot size={15}/>} onClick={() => setDialog('assist')}>模型辅助</Button>
          <Button type="primary" icon={<Download size={15}/>} onClick={() => setDialog('export')}>导出报告</Button>
        </div>
      </div>
      {report.demo && guide !== null && <ReportGuide report={report} ruleDiff={ruleDiff} step={guide}
        go={delta => setGuide(current => current === null ? 0 : Math.min(reportGuideSteps.length - 1, Math.max(0, current + delta)))}
        reset={() => setGuide(0)} exit={() => setGuide(null)} open={setDialog}/>}
      <main className="report-layout">
        <div className="workspace">
          <ReportDetail report={report} ruleDiff={ruleDiff} context={() => setDialog('context')}/>
        </div>
        <ReportSource report={report} uploading={uploading}
          upload={file => void uploadDocument(file)} retry={jobId => void retryJob(jobId)}
          review={() => setDialog('review')}/>
      </main>
    </div>
    {dialog === 'export' && <ExportReportDialog report={report} close={() => setDialog(undefined)}/>}
    {dialog === 'context' && <ContextDialog report={report} busy={busy}
      close={() => setDialog(undefined)} save={meta => submit(async () => {
        const updated = await updateReportMetadata(report.id, { version: report.version, metadata: meta })
        setReport(updated)
        toast.success('报告上下文已更新，结论已重新推导')
      })}/>}
    {dialog === 'assist' && <ReportAssistDialog report={report} busy={busy}
      close={() => setDialog(undefined)} adopt={async (candidateIndex, reason) => {
        setBusy(true)
        try {
          const updated = await adoptReportCandidate(report.id, { version: report.version, candidateIndex, reason })
          setReport(updated)
          toast.success('已采纳模型候选，结论已重新推导')
        } finally {
          setBusy(false)
        }
      }}/>}
    {dialog === 'review' && <ReviewDialog report={report} busy={busy}
      close={() => setDialog(undefined)} save={(decision, path, grade, reviewer, reason) => submit(async () => {
        const updated = await reviewReport(report.id, {
          version: report.version, decision, path, grade, reviewer, reason,
        })
        setReport(updated)
        toast.success(decision === '转复核' ? '已转待复核' : '已保存报告级复核')
      })}/>}
  </AppShell>
}
