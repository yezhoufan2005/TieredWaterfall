import createClient from 'openapi-fetch'
import type { components, paths } from './schema'

type Schemas = components['schemas']
export type Field = Schemas['Metadata']
export type RecordRow = Schemas['RecordRow']
export type Review = Schemas['ReviewRequest']
export type Task = Schemas['Task']
export type TaskSummary = Schemas['TaskSummary']
export type Rules = Schemas['Catalog']['rules']
export type ModelStatus = Schemas['ModelStatus']
export type ModelSettings = Schemas['ModelSettings']
export type RunState = Schemas['RunState']
export type Suggestion = Schemas['Suggestion']
export type BatchResult = Schemas['BatchResult']
export type TendencyStatus = Schemas['TendencyStatus']
export type ProjectRule = Schemas['ProjectRule']
export type Approval = Schemas['ApproveRequest']
export type CallRecord = Schemas['CallRecord']
export type Report = Schemas['Report']
export type ReportSummary = Schemas['ReportSummary']
export type ReportMetadata = Schemas['ReportMetadata']
export type ReportRequest = Schemas['ReportRequest']
export type ReportReview = Schemas['ReportReviewRequest']
export type ReportMetadataRequest = Schemas['ReportMetadataRequest']
export type ReportRule = Schemas['ReportRule']
export type ReportRuleRequest = Schemas['ReportRuleRequest']
export type ReportRuleDisableRequest = Schemas['ReportRuleDisableRequest']
export type RuleDiffState = Schemas['RuleDiffState']
export type RuleImpact = Schemas['RuleImpact']
export type ReportModelState = Schemas['ReportModelState']
export type ReportCallRecord = Schemas['ReportCallRecord']
export type ReportAdoptRequest = Schemas['ReportAdoptRequest']
export type ReportTemplate = Schemas['ReportTemplate']
export type ParseJob = Schemas['ParseJob']
export type Features = Schemas['Features']
export type Catalog = Schemas['Catalog']
export type EvaluationState = Schemas['EvaluationState']
export type EvaluationRun = Schemas['EvaluationRun']

// 与后端 runner.current 一致：建议针对当前复核次数和术语且未失败才可采纳
export const fresh = (s: Suggestion | undefined, row: RecordRow): s is Suggestion =>
  !!s && !s.error && s.basis.version === row.history.length && s.basis.term === row.term

const api = createClient<paths>()

function unwrap<T>(response: { data?: T; error?: unknown; response: Response }): T {
  if (response.data !== undefined) return response.data
  const detail = (response.error as {detail?: unknown})?.detail
  throw new Error(typeof detail === 'string' ? detail : `请求失败（${response.response.status}），请检查输入或服务状态`)
}

export async function getFeatures(): Promise<Features> {
  return unwrap(await api.GET('/api/features'))
}

export async function getCatalog(): Promise<Catalog> {
  return unwrap(await api.GET('/api/catalog'))
}

export async function getEvaluation(): Promise<EvaluationState> {
  return unwrap(await api.GET('/api/evaluation'))
}

export async function createTask(fields: Field[], name: string, tendencies = false): Promise<Task> {
  return unwrap(await api.POST('/api/tasks', { body: { fields, demo: !name, name: name || '雨水情 · 合成样例', tendencies } }))
}

export async function getTendencies(): Promise<Schemas['TendencyStatus']> {
  return unwrap(await api.GET('/api/tendencies'))
}

export async function getTask(task_id: number): Promise<Task> {
  return unwrap(await api.GET('/api/tasks/{task_id}', { params: { path: { task_id } } }))
}

export async function deleteTask(task_id: number): Promise<void> {
  const { response, error } = await api.DELETE('/api/tasks/{task_id}', { params: { path: { task_id } } })
  if (!response.ok) {
    const detail = (error as {detail?: unknown})?.detail
    throw new Error(typeof detail === 'string' ? detail : `删除失败（${response.status}）`)
  }
}

export async function getModel(): Promise<ModelStatus> {
  return unwrap(await api.GET('/api/model'))
}

export async function saveSettings(body: ModelSettings): Promise<ModelSettings> {
  return unwrap(await api.PUT('/api/model/settings', { body }))
}

export async function saveModelConfig(body: Schemas['ModelConfigRequest']): Promise<ModelStatus> {
  return unwrap(await api.PUT('/api/model/config', { body }))
}

// 导出地址带查询参数时直接给浏览器下载，不经前端解析
export const taskExportUrl = (task_id: number, rows?: number[]) =>
  `/api/tasks/${task_id}/export${rows ? `?rows=${rows.join(',')}` : ''}`
export const reportExportUrl = (report_id: number, part: 'all' | 'conclusion' | 'fields' = 'all') =>
  `/api/reports/${report_id}/export${part === 'all' ? '' : `?part=${part}`}`

export async function runStatus(task_id: number): Promise<RunState | null> {
  return unwrap(await api.GET('/api/tasks/{task_id}/model', { params: { path: { task_id } } }))
}

export async function taskUsage(task_id: number) {
  return unwrap(await api.GET('/api/tasks/{task_id}/model/usage', { params: { path: { task_id } } }))
}

export async function startRun(task_id: number, rows: number[] | null, retry = false): Promise<RunState> {
  return unwrap(await api.POST('/api/tasks/{task_id}/model', { params: { path: { task_id } }, body: { rows, retry } }))
}

export async function cancelRun(task_id: number): Promise<void> {
  const { response } = await api.DELETE('/api/tasks/{task_id}/model', { params: { path: { task_id } } })
  if (!response.ok) throw new Error(`取消失败（${response.status}）`)
}

export async function callRecords(task_id: number, row_id: number): Promise<CallRecord[]> {
  return unwrap(await api.GET('/api/tasks/{task_id}/rows/{row_id}/calls', { params: { path: { task_id, row_id } } }))
}

// 目录版本可带业务倾向、项目规则后缀，判断内置目录时取基础版本
export const baseVersion = (catalog: Task['catalog']) => catalog.version.split('+')[0]

export async function outbound(task_id: number, row_id: number): Promise<Record<string, string>> {
  return unwrap(await api.GET('/api/tasks/{task_id}/rows/{row_id}/outbound', { params: { path: { task_id, row_id } } }))
}

export async function adopt(task_id: number, row_id: number, version: number, reason: string): Promise<RecordRow> {
  return unwrap(await api.POST('/api/tasks/{task_id}/rows/{row_id}/adopt', {
    params: { path: { task_id, row_id } }, body: { version, reason },
  }))
}

export async function adoptBatch(task_id: number, rows: number[], reason: string): Promise<BatchResult> {
  return unwrap(await api.POST('/api/tasks/{task_id}/adopt', { params: { path: { task_id } }, body: { rows, reason } }))
}

export async function reviewBatch(
  task_id: number, rows: number[], path: string, grade: number, reason: string,
): Promise<Schemas['BatchReviewResult']> {
  return unwrap(await api.POST('/api/tasks/{task_id}/reviews/batch', {
    params: { path: { task_id } }, body: { rows, path, grade, reason },
  }))
}

export async function approveRule(task_id: number, row_id: number, body: Approval): Promise<ProjectRule> {
  return unwrap(await api.POST('/api/tasks/{task_id}/rows/{row_id}/rules', { params: { path: { task_id, row_id } }, body }))
}

export async function listRules(demo: boolean): Promise<ProjectRule[]> {
  return unwrap(await api.GET('/api/rules', { params: { query: { demo } } }))
}

export async function disableRule(rule_id: number, by: string, reason: string): Promise<ProjectRule> {
  return unwrap(await api.POST('/api/rules/{rule_id}/disable', { params: { path: { rule_id } }, body: { by, reason } }))
}

export async function listTasks(limit = 30): Promise<TaskSummary[]> {
  return unwrap(await api.GET('/api/tasks', { params: { query: { limit } } }))
}

export async function review(task_id: number, row_id: number, body: Review): Promise<RecordRow> {
  return unwrap(await api.POST('/api/tasks/{task_id}/rows/{row_id}/reviews', {
    params: { path: { task_id, row_id } }, body,
  }))
}

export async function previewExcel(file: File): Promise<Schemas['Preview']> {
  return unwrap(await api.POST('/api/preview', {
    body: { file: file.name },
    bodySerializer: () => {
      const form = new FormData()
      form.append('file', file)
      return form
    },
  }))
}

export async function listReports(): Promise<ReportSummary[]> {
  return unwrap(await api.GET('/api/reports', { params: { query: { limit: 30 } } }))
}

export async function deleteReport(report_id: number): Promise<void> {
  const { error } = await api.DELETE('/api/reports/{report_id}', { params: { path: { report_id } } })
  if (error) throw new Error(typeof error.detail === 'string' ? error.detail : '删除报告失败')
}

export async function getReport(report_id: number): Promise<Report> {
  return unwrap(await api.GET('/api/reports/{report_id}', { params: { path: { report_id } } }))
}

// 批量导出由后端打包 ZIP，直接取二进制响应，避免解析为 JSON
export async function exportReports(ids: number[]): Promise<Blob> {
  const response = await fetch('/api/reports/export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  })
  if (!response.ok) {
    let detail = ''
    try {
      const data = await response.json() as { detail?: unknown }
      detail = typeof data.detail === 'string' ? data.detail : ''
    } catch {
      // 非 JSON 响应时使用状态码提示
    }
    throw new Error(detail || `批量导出失败（${response.status}）`)
  }
  return response.blob()
}

export async function createReport(body: ReportRequest): Promise<Report> {
  return unwrap(await api.POST('/api/reports', { body }))
}

export async function listReportTemplates(): Promise<ReportTemplate[]> {
  return unwrap(await api.GET('/api/report-templates'))
}

export async function updateReportMetadata(
  report_id: number, body: ReportMetadataRequest,
): Promise<Report> {
  return unwrap(await api.PUT('/api/reports/{report_id}/metadata', {
    params: { path: { report_id } }, body,
  }))
}

export async function reviewReport(report_id: number, body: ReportReview): Promise<Report> {
  return unwrap(await api.POST('/api/reports/{report_id}/reviews', {
    params: { path: { report_id } }, body,
  }))
}

export async function uploadReportDocument(report_id: number, file: File): Promise<Report> {
  return unwrap(await api.POST('/api/reports/{report_id}/documents', {
    params: { path: { report_id }, query: { background: true } },
    body: { file: file.name },
    bodySerializer: () => {
      const form = new FormData()
      form.append('file', file)
      return form
    },
  }))
}

export async function retryReportParseJob(report_id: number, job_id: number): Promise<Report> {
  return unwrap(await api.POST('/api/reports/{report_id}/parse-jobs/{job_id}/retry', {
    params: { path: { report_id, job_id } },
  }))
}

export async function getReportModel(report_id: number): Promise<ReportModelState> {
  return unwrap(await api.GET('/api/reports/{report_id}/model', { params: { path: { report_id } } }))
}

export async function runReportModel(report_id: number): Promise<ReportModelState> {
  return unwrap(await api.POST('/api/reports/{report_id}/model', { params: { path: { report_id } } }))
}

export async function reportModelOutbound(report_id: number): Promise<Record<string, string>> {
  return unwrap(await api.GET('/api/reports/{report_id}/model/outbound', { params: { path: { report_id } } }))
}

export async function reportModelCalls(report_id: number): Promise<ReportCallRecord[]> {
  return unwrap(await api.GET('/api/reports/{report_id}/model/calls', { params: { path: { report_id } } }))
}

export async function adoptReportCandidate(
  report_id: number, body: ReportAdoptRequest,
): Promise<Report> {
  return unwrap(await api.POST('/api/reports/{report_id}/model/adopt', {
    params: { path: { report_id } }, body,
  }))
}

export async function listReportRules(demo = false): Promise<ReportRule[]> {
  return unwrap(await api.GET('/api/report-rules', { params: { query: { demo } } }))
}

export async function createReportRule(body: ReportRuleRequest): Promise<ReportRule> {
  return unwrap(await api.POST('/api/report-rules', { body }))
}

export async function previewReportRule(body: ReportRuleRequest): Promise<RuleImpact> {
  return unwrap(await api.POST('/api/report-rules/preview', { body }))
}

export async function getReportRuleDiff(report_id: number): Promise<RuleDiffState> {
  return unwrap(await api.GET('/api/reports/{report_id}/rule-diff', {
    params: { path: { report_id } },
  }))
}

export async function disableReportRule(rule_id: number, body: ReportRuleDisableRequest): Promise<ReportRule> {
  return unwrap(await api.POST('/api/report-rules/{rule_id}/disable', {
    params: { path: { rule_id } }, body,
  }))
}
