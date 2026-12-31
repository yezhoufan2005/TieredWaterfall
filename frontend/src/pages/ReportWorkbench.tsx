import { useEffect, useRef, useState } from 'react'
import { Button, message } from 'antd'
import { Bot, Download, FileText, Lightbulb } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useRefresh } from '../app/refresh'
import { navigate } from '../app/router'
import {
  adoptReportCandidate, getReport, getReportRuleDiff, retryReportParseJob, reviewReport,
  updateReportMetadata, uploadReportDocument, type Report, type RuleDiffState,
} from '../lib/api'
import { ContextDialog, ExportReportDialog, ReviewDialog } from '../features/reports/ReportDialogs'
import { ReportAssistDialog } from '../features/reports/ReportAssist'
import { ReportDetail, ReportSource } from '../features/reports/ReportDetail'
import { ReportGuide, reportGuideSteps } from '../features/reports/ReportGuide'
import type { ReportDialog } from '../features/reports/shared'
import { EmptyState, Loading } from '../components/ui'

// 报告工作台：与字段工作台对齐，全页展示报告结论、依据、原文和复核记录
export function ReportWorkbenchPage({ reportId }: { reportId: number }) {
  const [report, setReport] = useState<Report>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [dialog, setDialog] = useState<ReportDialog>()
  const [ruleDiff, setRuleDiff] = useState<RuleDiffState>()
  const [guide, setGuide] = useState<number | null>(() => {
    const raw = new URLSearchParams(location.search).get('guide')
    if (raw === null) return null
    const step = Number(raw)
    return Number.isInteger(step) ? Math.min(reportGuideSteps.length - 1, Math.max(0, step)) : null
  })
  const [toast, context] = message.useMessage()
  // 本地复核/采纳/上传后递增；轮询或刷新拉回的旧数据不覆盖刚做的修改
  const localSeq = useRef(0)
  function applyReport(next: Report) {
    localSeq.current += 1
    setReport(next)
  }

  function reload() {
    const seq = localSeq.current
    getReport(reportId).then(value => {
      if (localSeq.current !== seq) return
      setError('')
      setReport(value)
    }).catch(e => {
      const text = e instanceof Error ? e.message : '报告加载失败'
      // 已有内容时只提示，不把页面替换为错误页
      if (reportRef.current) toast.error(text)
      else setError(text)
    })
  }
  const reportRef = useRef<Report | undefined>(undefined)
  useEffect(() => { reportRef.current = report }, [report])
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
    let timer: ReturnType<typeof setTimeout>
    // 上一次请求完成后再安排下一次，避免慢响应时请求堆叠
    const poll = async () => {
      const seq = localSeq.current
      try {
        const next = await getReport(report.id)
        if (cancelled) return
        const active = (next.parseJobs ?? []).some(job => job.status === '排队中' || job.status === '解析中')
        // 解析完成会推进报告版本和结论；请求期间本地若有复核/采纳则跳过本次，避免覆盖
        if (localSeq.current === seq) setReport(current => current?.id === next.id ? next : current)
        if (!active) {
          const latest = (next.parseJobs ?? []).slice(0, 5)
          const failed = latest.filter(job => job.status === '已中断' || job.status === '失败')
          if (failed.length) toast.warning(`解析未完成：${failed[0].filename} · ${failed[0].message || failed[0].status}`)
          else toast.success('报告解析已完成，可在详情中查看章节与表格')
        }
      } catch {
        // 轮询失败时保留当前状态，下一次继续刷新
      }
      if (!cancelled) timer = setTimeout(poll, 1000)
    }
    timer = setTimeout(poll, 1000)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [report?.id, parsing]) // eslint-disable-line react-hooks/exhaustive-deps

  async function uploadDocument(file: File | undefined) {
    if (!file || !report) return
    setUploading(true)
    try {
      const updated = await uploadReportDocument(report.id, file)
      applyReport(updated)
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
      applyReport(updated)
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
        applyReport(updated)
        toast.success('报告上下文已更新，结论已重新推导')
      })}/>}
    {dialog === 'assist' && <ReportAssistDialog report={report} busy={busy}
      close={() => setDialog(undefined)} adopt={async (candidateIndex, reason) => {
        setBusy(true)
        try {
          const updated = await adoptReportCandidate(report.id, { version: report.version, candidateIndex, reason })
          applyReport(updated)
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
        applyReport(updated)
        toast.success(decision === '转复核' ? '已转待复核' : '已保存报告级复核')
      })}/>}
  </AppShell>
}
