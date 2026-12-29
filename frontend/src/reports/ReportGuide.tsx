import { Button } from 'antd'
import { ChevronLeft, ChevronRight, Monitor, RotateCcw, X } from 'lucide-react'
import type { Report, RuleDiffState } from '../api'
import type { ReportDialog } from './shared'
import { usePresentation } from '../presentation'

export type ReportGuideStep = {
  title: string
  action?: { label: string; dialog: ReportDialog }
  // 文案由当前报告结论和规则差异生成，调整上下文或复核后如实反映
  text: (report: Report, ruleDiff?: RuleDiffState) => string
}

export const reportGuideSteps: ReportGuideStep[] = [
  {
    title: '报告级聚合：字段最高级别作为基线',
    text: report => {
      const c = report.conclusion
      return `当前结论：${c.path || '未形成分类路径'} · ${c.grade ?? '–'} 级（${c.gradeLevel || '待复核'}），`
        + `基线来自关联字段任务 #${report.taskId} 的最高级别 ${c.baselineGrade ?? '–'} 级。`
        + '报告不重复判定字段，字段复核或上下文变化后报告结论实时重新推导'
    },
  },
  {
    title: '上下文与场景：组合放大触发 R2',
    action: { label: '调整上下文', dialog: 'context' },
    text: report => {
      const c = report.conclusion
      const rule = (c.adjustments ?? []).find(item => item.ruleId === 'R2')
      return rule
        ? `已触发 ${rule.ruleId} · ${rule.title}（${rule.fromGrade ?? '–'} → ${rule.toGrade ?? '–'} 级），最多提一级，依据写入证据链`
        : '当前未触发组合放大。点击“调整上下文”，添加“关联部门：多个业务部门”或“覆盖度：全国水文测站数据”等带来源的场景要素，保存后重新推导'
    },
  },
  {
    title: '公开服务冲突与脱敏结果转人工复核',
    action: { label: '调整上下文', dialog: 'context' },
    text: report => {
      const c = report.conclusion
      const rules = (c.adjustments ?? []).map(item => item.ruleId)
      const triggered = ['R3', 'R4'].filter(id => rules.includes(id))
      return `当前共享范围「${report.metadata.sharingScope}」、发布形式「${report.metadata.releaseForm}」`
        + (triggered.length ? `，已触发 ${triggered.join('、')}：公开服务与较高基线冲突或脱敏降级候选转复核，衍生数据说明保留在调整依据中`
          : '。修改为“公开服务”或“脱敏结果”后保存，系统给出冲突或降级候选并转人工复核，不自动降级')
    },
  },
  {
    title: '规则冻结核对：报告快照与当前生效规则',
    text: (report, ruleDiff) => {
      if (!ruleDiff) return `报告冻结规则版本 ${report.rulesVersion}，正在比较当前生效规则`
      const changed = ruleDiff.diff.changed || ruleDiff.preview.changedGrade || ruleDiff.preview.changedStatus
      return `冻结规则版本 ${ruleDiff.diff.frozenVersion}，当前生效版本 ${ruleDiff.diff.currentVersion}；`
        + (changed ? `新增 ${(ruleDiff.diff.added ?? []).length} 条、停用或变化 ${(ruleDiff.diff.removed ?? []).length} 条，按当前规则预评估为 ${ruleDiff.preview.grade ?? '–'} 级 · ${ruleDiff.preview.status}（只读）`
          : '两者一致，已有报告保持创建时的规则快照，当前规则预评估无级别或状态变化')
    },
  },
  {
    title: '模型候选辅助与人工采纳边界',
    action: { label: '模型辅助', dialog: 'assist' },
    text: report => '模型只从已解析章节、表格提出上下文与定级要素候选并附证据编号，由程序校验后展示；'
      + `采纳须逐条填写理由，采纳后才写入报告元数据并重新推导。未配置或断网时可展开“回看已存报告调用记录”。当前版本 v${report.version}`,
  },
  {
    title: '人工复核与导出闭环',
    action: { label: '人工复核', dialog: 'review' },
    text: report => `当前状态「${report.conclusion.status}」。完成报告级人工复核后，导出包含“报告结论”和“字段依据”两个工作表；`
      + '报告级复核与字段任务复核相互独立，历史记录保留复核人、时间与依据',
  },
]

export function ReportGuide({ report, ruleDiff, step, go, reset, exit, open }: {
  report: Report
  ruleDiff?: RuleDiffState
  step: number
  go: (delta: number) => void
  reset: () => void
  exit: () => void
  open: (dialog: ReportDialog) => void
}) {
  const { on, toggle } = usePresentation()
  const current = reportGuideSteps[step]
  return <section className="guide" aria-label="报告演示引导" aria-live="polite">
    <div className="guide-head">
      <span className="guide-badge">报告演示 · 合成样例</span>
      <small>{step + 1} / {reportGuideSteps.length}</small>
      <h2>{current.title}</h2>
      <div className="guide-actions">
        {current.action && <Button size="small" onClick={() => open(current.action!.dialog)}>{current.action.label}</Button>}
        <Button size="small" icon={<ChevronLeft size={15}/>} disabled={!step} onClick={() => go(-1)}>上一步</Button>
        {step < reportGuideSteps.length - 1
          ? <Button size="small" type="primary" onClick={() => go(1)}>下一步<ChevronRight size={15}/></Button>
          : <Button size="small" type="primary" onClick={exit}>完成</Button>}
        <Button type="text" size="small" icon={<RotateCcw size={14}/>} onClick={reset}>回到第一步</Button>
        <Button type="text" size="small" icon={<Monitor size={14}/>} aria-pressed={on} onClick={toggle}>投屏</Button>
        <Button type="text" size="small" aria-label="结束演示" icon={<X size={15}/>} onClick={exit}/>
      </div>
    </div>
    <p>{current.text(report, ruleDiff)}</p>
  </section>
}
