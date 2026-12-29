import type { EvaluationRun, EvaluationState } from './api'
import { count, stamp } from './reports/shared'

type Metric = Record<string, unknown>

const labels: Record<string, string> = {
  cases: '案例数',
  all: '综合命中',
  grade: '级别',
  status: '状态',
  rules: '规则',
  gaps: '缺口',
  mixed: '混合路径',
  fields: '字段一致',
  checked: '人工核对',
  agree: '一致',
  files: '文件',
  parsed: '已解析',
}

function isHitTotal(value: unknown): value is { hit: number; total: number } {
  return !!value && typeof value === 'object' && typeof (value as Metric).hit === 'number'
    && typeof (value as Metric).total === 'number'
}

export function metricText(value: unknown): string {
  if (typeof value === 'number') return count.format(value)
  if (isHitTotal(value)) {
    const total = value.total
    const rate = total > 0 ? Math.round((value.hit / total) * 100) : 0
    return `${value.hit}/${total}（${rate}%）`
  }
  if (typeof value === 'string') return value
  return ''
}

function MetricGrid({ metrics }: { metrics: Record<string, unknown> }) {
  const entries = Object.entries(metrics).filter(([, value]) => metricText(value) !== '')
  if (!entries.length) return <p className="muted">暂无指标</p>
  return <dl className="eval-metrics">
    {entries.map(([key, value]) => <div key={key}>
      <dt>{labels[key] ?? key}</dt><dd>{metricText(value)}</dd>
    </div>)}
  </dl>
}

function SummaryEntries({ summary }: { summary: Record<string, unknown> }) {
  const entries = Object.entries(summary).filter(([, value]) => typeof value !== 'object')
  if (!entries.length) return <p className="muted">暂无摘要</p>
  return <MetricGrid metrics={Object.fromEntries(entries)}/>
}

// 最近一次评估摘要卡：首页和评估中心共用，只展示指标摘要，不展示原始材料
export function EvaluationSummaryCard({ evaluation }: { evaluation?: EvaluationState }) {
  if (!evaluation?.available || !evaluation.latest) return null
  const latest = evaluation.latest
  const benchmark = latest.benchmark
  const all = benchmark?.metrics?.all
  const manual = latest.manual?.available ? latest.manual.summary : undefined
  return <section className="card eval-card" aria-label="最近评估摘要">
    <div className="card-head">
      <h2>最近评估摘要</h2>
      <small>{latest.time ? stamp.format(new Date(latest.time)) : '时间未知'}</small>
    </div>
    <div className="eval-highlights">
      {benchmark && <div><span>合成基准</span><strong>{all ? metricText(all) : `${benchmark.cases} 个案例`}</strong>
        <small>{benchmark.cases} 个案例 · 综合命中</small></div>}
      {latest.templates && <div><span>模板指标</span><strong>{latest.templates.metrics?.fields ? metricText(latest.templates.metrics.fields) : '—'}</strong>
        <small>报告模板字段一致率</small></div>}
      {manual && <div><span>人工核对</span><strong>{isHitTotal(manual) ? metricText(manual) : `${metricText(manual.checked ?? manual.checked)}`}</strong>
        <small>{metricText(manual.agree ?? '') ? `一致 ${metricText(manual.agree)} / ${metricText(manual.checked)}` : '人工核对摘要'}</small></div>}
      {latest.public?.available && <div><span>公开结构</span><strong>{metricText(latest.public.summary?.parsed ?? '')}/{metricText(latest.public.summary?.files ?? '')}</strong>
        <small>已解析 / 文件</small></div>}
    </div>
    <p className="muted">指标来自本地评估脚本输出，仅展示摘要，不包含原始材料</p>
  </section>
}

function RunBlock({ run }: { run: EvaluationRun }) {
  const benchmark = run.benchmark
  const ablations = Object.entries(benchmark?.ablations ?? {})
  return <div className="eval-run">
    <div className="entry">
      <strong>评估运行 · {run.time ? stamp.format(new Date(run.time)) : '时间未知'}</strong>
      {benchmark && <small>合成基准 {benchmark.cases} 个案例</small>}
    </div>
    {benchmark && <section>
      <h4>合成基准</h4>
      <MetricGrid metrics={benchmark.metrics ?? {}}/>
      {ablations.length > 0 && <div className="table-wrap"><table className="records eval-ablations" aria-label="消融对比">
        <thead><tr><th>配置</th><th>综合命中</th><th>级别</th><th>状态</th><th>规则</th><th>缺口</th></tr></thead>
        <tbody>{ablations.map(([name, metrics]) => <tr key={name}>
          <td><b>{name}</b></td>
          <td>{metrics.all ? metricText(metrics.all) : '—'}</td>
          <td>{metrics.grade ? metricText(metrics.grade) : '—'}</td>
          <td>{metrics.status ? metricText(metrics.status) : '—'}</td>
          <td>{metrics.rules ? metricText(metrics.rules) : '—'}</td>
          <td>{metrics.gaps ? metricText(metrics.gaps) : '—'}</td>
        </tr>)}</tbody>
      </table></div>}
    </section>}
    {run.templates && <section>
      <h4>报告模板</h4>
      <MetricGrid metrics={run.templates.metrics ?? {}}/>
    </section>}
    {run.manual && <section>
      <h4>人工核对</h4>
      {run.manual.available ? <SummaryEntries summary={run.manual.summary ?? {}}/> : <p className="muted">未运行人工核对</p>}
    </section>}
    {run.public && <section>
      <h4>公开结构</h4>
      {run.public.available ? <SummaryEntries summary={run.public.summary ?? {}}/> : <p className="muted">未运行公开结构评估</p>}
    </section>}
  </div>
}

// 模型与评估中心的评估摘要：最近一次完整摘要和最近运行记录
export function EvaluationPanel({ evaluation, error }: { evaluation?: EvaluationState; error?: string }) {
  if (error) return <p className="error" role="alert">{error}</p>
  if (!evaluation) return <p className="muted">正在载入评估摘要…</p>
  if (!evaluation.available || !evaluation.latest) {
    return <div className="empty-state">
      <p>暂无本地评估输出</p>
      <p className="muted">运行评估脚本（如 evaluate_reports.py）后将结果 JSON 输出到 TW_EVALUATION_DIR 目录，默认 .local/evaluation/reports，此处会展示最近一次摘要与运行记录</p>
    </div>
  }
  const runs = evaluation.runs ?? []
  return <>
    <p className="muted">数据来自本地评估脚本输出目录（默认 .local/evaluation/reports），只展示指标摘要和运行时间，不展示原始敏感材料</p>
    {evaluation.latest && <RunBlock run={evaluation.latest}/>}
    {runs.length > 1 && <section>
      <h4>最近运行记录</h4>
      <div className="table-wrap"><table className="records" aria-label="评估运行记录">
        <thead><tr><th>运行时间</th><th>合成基准案例</th><th>综合命中</th><th>模板字段</th><th>人工核对</th><th>公开结构</th></tr></thead>
        <tbody>{runs.map((run, index) => {
          const manual = run.manual?.available ? run.manual.summary : undefined
          const publicSummary = run.public?.available ? run.public.summary : undefined
          return <tr key={`${run.time}:${index}`}>
            <td><b>{run.time ? stamp.format(new Date(run.time)) : '时间未知'}</b></td>
            <td>{run.benchmark?.cases ?? '—'}</td>
            <td>{run.benchmark?.metrics?.all ? metricText(run.benchmark.metrics.all) : '—'}</td>
            <td>{run.templates?.metrics?.fields ? metricText(run.templates.metrics.fields) : '—'}</td>
            <td>{manual && isHitTotal(manual) ? metricText(manual) : manual ? `${metricText(manual.agree ?? '')}/${metricText(manual.checked ?? '')}` : '—'}</td>
            <td>{publicSummary ? `${metricText(publicSummary.parsed ?? '')}/${metricText(publicSummary.files ?? '')}` : '—'}</td>
          </tr>
        })}</tbody>
      </table></div>
    </section>}
  </>
}
