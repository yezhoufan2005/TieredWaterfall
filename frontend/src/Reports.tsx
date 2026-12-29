import { useEffect, useRef, useState } from 'react'
import { AppShell } from './app/AppShell'
import { navigate } from './app/router'
import { Button, Checkbox, Input, Select, message } from 'antd'
import { ArrowLeft, Download, FileText, Plus, RefreshCw, Search, ShieldCheck } from 'lucide-react'
import {
  adoptReportCandidate, createReport, exportReports, getReport, getReportRuleDiff, listReports,
  retryReportParseJob, reviewReport, updateReportMetadata, uploadReportDocument,
  type Report, type ReportSummary, type RuleDiffState,
} from './api'
import { ContextDialog, CreateReportDialog, ReviewDialog } from './reports/ReportDialogs'
import { ReportAssistDialog } from './reports/ReportAssist'
import { ReportDetail } from './reports/ReportDetail'
import { ReportGuide, reportGuideSteps } from './reports/ReportGuide'
import { ReportRulesPanel, RulesDialog } from './reports/ReportRules'
import type { ReportDialog } from './reports/shared'

const statusOrder = ['待复核', '待确认', '已匹配', '已复核'] as const
type StatusFilter = '全部状态' | (typeof statusOrder)[number]
type TimeFilter = '全部时间' | '最近 7 天' | '最近 30 天'

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function Reports({ taskId, reportId }: { taskId?: number; reportId?: number }) {
  const queryTask = Number(new URLSearchParams(location.search).get('task')) || undefined
  const activeTaskId = taskId ?? queryTask
  const [reports, setReports] = useState<ReportSummary[]>([])
  const [selected, setSelected] = useState<Report>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<ReportDialog | undefined>(() => new URLSearchParams(location.search).get('create') === '1' ? 'create' : undefined)
  const [uploading, setUploading] = useState(false)
  const [ruleDiff, setRuleDiff] = useState<RuleDiffState>()
  const [checked, setChecked] = useState<number[]>([])
  const [exporting, setExporting] = useState(false)
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('全部状态')
  const [typeFilter, setTypeFilter] = useState('全部类型')
  const [timeFilter, setTimeFilter] = useState<TimeFilter>('全部时间')
  const [query, setQuery] = useState('')
  const [guide, setGuide] = useState<number | null>(() => {
    const step = new URLSearchParams(location.search).get('guide')
    return step === null ? null : Math.min(reportGuideSteps.length - 1, Math.max(0, Number(step) || 0))
  })
  const [clock, setClock] = useState(0)
  const [toast, context] = message.useMessage()
  const lastParsing = useRef<number>(0)

  async function refreshList(prefer?: number) {
    const items = await listReports()
    setReports(items)
    setChecked(current => current.filter(id => items.some(item => item.id === id)))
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
    const params = new URLSearchParams()
    if (activeTaskId) params.set('task', String(activeTaskId))
    if (guide !== null && selected.demo) params.set('guide', String(guide))
    const query = params.toString()
    history.replaceState(null, '', `/reports/${selected.id}${query ? `?${query}` : ''}`)
  }, [selected, activeTaskId, guide])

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

  // 时间筛选以进入页面时刻为基准，状态只在定时回调中更新，避免渲染期读取系统时间
  useEffect(() => {
    const timer = setTimeout(() => setClock(Date.now()), 0)
    return () => clearTimeout(timer)
  }, [])

  // 后台解析中每秒刷新进度；解析结束时提示并刷新列表
  const parsingJobs = (selected?.parseJobs ?? []).filter(job => job.status === '排队中' || job.status === '解析中')
  const parsing = parsingJobs.length > 0
  const selectedReportId = selected?.id
  useEffect(() => {
    if (selectedReportId === undefined || !parsing) return
    const id = selectedReportId
    let cancelled = false
    lastParsing.current = Date.now()
    const timer = setInterval(async () => {
      try {
        const next = await getReport(id)
        if (cancelled) return
        setSelected(current => current?.id === id ? next : current)
        const active = (next.parseJobs ?? []).some(job => job.status === '排队中' || job.status === '解析中')
        if (!active) {
          const latest = (next.parseJobs ?? []).slice(0, 5)
          const failed = latest.filter(job => job.status === '已中断' || job.status === '失败')
          if (failed.length) toast.warning(`解析未完成：${failed[0].filename} · ${failed[0].message || failed[0].status}`)
          else toast.success('报告解析已完成，可在详情中查看章节与表格')
          await refreshList(id)
        }
      } catch {
        // 轮询失败时保留当前状态，下一次继续刷新
      }
    }, 1000)
    return () => { cancelled = true; clearInterval(timer) }
  }, [selectedReportId, parsing]) // eslint-disable-line react-hooks/exhaustive-deps

  async function uploadDocument(file: File | undefined) {
    if (!file || !selected) return
    setUploading(true)
    try {
      const updated = await uploadReportDocument(selected.id, file)
      setSelected(updated)
      await refreshList(updated.id)
      toast.success('报告文件已加入后台解析，可离开页面继续操作')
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
    try {
      const next = await getReport(id)
      setSelected(next)
      if (!next.demo) setGuide(null)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '报告加载失败')
    } finally { setBusy(false) }
  }

  async function submit(action: () => Promise<void>) {
    setBusy(true)
    try { await action(); setDialog(undefined) } catch (e) {
      toast.error(e instanceof Error ? e.message : '请求失败')
    } finally {
      setBusy(false)
    }
  }

  async function batchExport() {
    if (!checked.length) return
    setExporting(true)
    try {
      const blob = await exportReports(checked)
      triggerDownload(blob, `reports-${checked.length}.zip`)
      toast.success(`已导出 ${checked.length} 份报告（ZIP）`)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '批量导出失败')
    } finally {
      setExporting(false)
    }
  }

  const types = Array.from(new Set(reports.map(item => item.reportType).filter(Boolean))) as string[]
  const needle = query.trim().toLowerCase()
  const cutoff = timeFilter === '最近 7 天' ? 7 : timeFilter === '最近 30 天' ? 30 : 0
  const visible = reports.filter(item => {
    if (statusFilter !== '全部状态' && item.status !== statusFilter) return false
    if (typeFilter !== '全部类型' && (item.reportType || '未填写') !== typeFilter) return false
    if (cutoff > 0 && item.createdAt) {
      const days = (clock - new Date(item.createdAt).getTime()) / 86400000
      if (days > cutoff) return false
    }
    if (needle && !`#${item.id} ${item.name} ${item.reportType} ${item.path} ${item.status}`.toLowerCase().includes(needle)) return false
    return true
  })
  const visibleIds = visible.map(item => item.id)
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
  const filtered = statusFilter !== '全部状态' || typeFilter !== '全部类型' || timeFilter !== '全部时间' || needle.length > 0

  return <AppShell route={selected ? { page: 'report', id: selected.id } : { page: 'reports' }} mode={selected?.demo ? '演示目录 · 合成样例' : 'SL/T 864 · 1 至 5 级'}>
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
    {selected?.demo && guide !== null && selected.conclusion && <ReportGuide report={selected} ruleDiff={ruleDiff} step={guide}
      go={delta => setGuide(current => current === null ? 0 : Math.min(reportGuideSteps.length - 1, Math.max(0, current + delta)))}
      reset={() => setGuide(0)} exit={() => setGuide(null)} open={setDialog}/>}
    <main className={reports.length === 0 ? 'report-empty' : undefined}>
      <div className="workspace report-list">
        <div className="tools report-tools">
          <div className="tools-row">
            <strong>报告列表</strong>
            <span className="muted">共 {reports.length} 份{filtered && ` · 匹配 ${visible.length} 份`}</span>
            {reports.length > 0 && <div className="report-batch">
              <Button size="small" icon={<Download size={14}/>} disabled={!checked.length} loading={exporting}
                onClick={() => void batchExport()}>批量导出所选{checked.length ? `（${checked.length}）` : ''}</Button>
              {checked.length > 0 && <Button size="small" type="link" onClick={() => setChecked([])}>清除选择</Button>}
            </div>}
          </div>
          <div className="report-filters">
            <Input size="small" aria-label="搜索报告" placeholder="搜索报告名称、类型或路径" prefix={<Search size={14}/>}
              value={query} allowClear onChange={e => setQuery(e.target.value)}/>
            <Select size="small" aria-label="按状态筛选" value={statusFilter} onChange={setStatusFilter}
              options={['全部状态', ...statusOrder].map(name => ({ value: name, label: name }))}/>
            <Select size="small" aria-label="按类型筛选" value={typeFilter} onChange={setTypeFilter}
              options={['全部类型', ...types, ...(reports.some(item => !item.reportType) ? ['未填写'] : [])].map(name => ({ value: name, label: name }))}/>
            <Select size="small" aria-label="按时间筛选" value={timeFilter} onChange={setTimeFilter}
              options={['全部时间', '最近 7 天', '最近 30 天'].map(name => ({ value: name, label: name }))}/>
          </div>
        </div>
        {error && <div className="empty" role="alert">{error}</div>}
        {!error && <div className="list"><table className="records report-table" aria-label="报告列表">
          <thead><tr>
            <th className="select-cell"><Checkbox aria-label="选择全部报告" checked={allChecked} indeterminate={someChecked}
              disabled={!visibleIds.length} onChange={e => toggleAll(e.target.checked)}/></th>
            <th>报告</th><th>类型</th><th>级别</th><th>版本</th><th>状态</th>
          </tr></thead>
          <tbody>{visible.map(item => <tr key={item.id} aria-selected={item.id === selected?.id} onClick={() => void choose(item.id)}>
            <td className="select-cell" onClick={event => event.stopPropagation()}>
              <Checkbox aria-label={`选择报告 ${item.name}`} checked={checked.includes(item.id)}
                onChange={e => toggleOne(item.id, e.target.checked)}/>
            </td>
            <td><b>{item.name}</b><span className="muted report-path">{item.path || '未形成主路径'}</span></td>
            <td>{item.reportType || '–'}</td>
            <td>{item.grade ? `${item.grade} 级` : '–'}</td>
            <td><span className="report-version">v{item.version}</span>{item.pendingRows > 0 && <small className="report-pending">待核对 {item.pendingRows} 项</small>}</td>
            <td><span className="status" data-status={item.status}>{item.status}</span></td>
          </tr>)}</tbody>
        </table>
        {reports.length === 0 && <div className="empty">还没有报告任务<Button type="link" onClick={() => setDialog('create')}>新建报告</Button></div>}
        {reports.length > 0 && visible.length === 0 && <div className="empty">没有匹配的报告
          <Button type="link" onClick={() => { setStatusFilter('全部状态'); setTypeFilter('全部类型'); setTimeFilter('全部时间'); setQuery('') }}>清除筛选</Button></div>}
        </div>}
      </div>
      {selected && selected.conclusion ? <ReportDetail report={selected} ruleDiff={ruleDiff} busy={busy} uploading={uploading}
        action={setDialog} upload={file => void uploadDocument(file)} retry={jobId => void retryJob(jobId)}/>
        : <aside className="details empty">请选择或新建报告</aside>}
    </main>
    {dialog === 'create' && <CreateReportDialog taskId={activeTaskId} busy={busy} close={() => setDialog(undefined)}
      save={(name, selectedTask, meta, templateId) => submit(async () => {
        const created = await createReport({ name, taskId: selectedTask, metadata: meta, templateId, demo: false, tendencies: false })
        await refreshList(created.id)
        setSelected(created)
      })}/>}
    {dialog === 'rules' && <RulesDialog close={() => setDialog(undefined)}/>}
    {selected && selected.conclusion && dialog === 'context' && <ContextDialog report={selected} busy={busy}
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

export { ReportRulesPanel }
