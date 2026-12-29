import { useState } from 'react'
import { Button, message } from 'antd'
import { CheckCircle2, FileText, Monitor, Presentation } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useFeatures } from '../app/features'
import { navigate } from '../app/router'
import { createReport, createTask, type ReportMetadata } from '../api'
import { emptyMeta } from '../reports/shared'
import { reportGuideSteps } from '../reports/ReportGuide'
import { samples } from '../samples'
import { usePresentation } from '../presentation'

const points = [
  '使用合成样例，不包含真实材料或真实凭据',
  '按标准规则给出可解释的术语、分类路径和级别',
  '演示引导逐步定位关键词段，展示证据与人工复核边界',
  '断网时仍可运行规则、查看历史与导出结果',
]

const fieldScript = ['两阶段判定', '标准最低参考', '同名字段区分业务', '多条规则不自动选择', '证据不足停在第一阶段', '唯一命中复用规则']

export function DemoPage() {
  const features = useFeatures()
  const [busy, setBusy] = useState<'field' | 'report'>()
  const [toast, context] = message.useMessage()
  const { on, toggle } = usePresentation()

  async function startFields() {
    setBusy('field')
    try {
      const task = await createTask(samples, '')
      navigate(`/fields/${task.id}?guide=0`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '演示任务创建失败')
    } finally {
      setBusy(undefined)
    }
  }

  // 报告级演示直接在演示分区创建报告，关联 12 条合成样例，不触碰真实任务与项目规则
  async function startReport() {
    setBusy('report')
    try {
      const metadata: ReportMetadata = {
        ...emptyMeta(),
        title: '2024年示例水资源公报',
        reportType: '年度水资源公报',
        issuer: '演示单位',
        region: '演示流域',
        period: '2024年',
        purpose: '答辩演示',
        sharingScope: '内部使用',
        releaseForm: '原始明细',
        description: '合成样例报告，用于演示报告级聚合、上下文调整、规则版本差异和人工复核边界',
      }
      const report = await createReport({ name: '演示报告 · 合成样例', fields: samples, metadata, demo: true, tendencies: false })
      navigate(`/reports/${report.id}?guide=0`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '演示报告创建失败')
    } finally {
      setBusy(undefined)
    }
  }

  return <AppShell route={{ page: 'demo' }} mode={on ? '演示目录 · 投屏模式' : '演示目录'}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>演示模式</h1><p className="muted">用合成样例和步骤引导说明系统如何依据标准规则判定，并明确人机边界</p></div>
        <div className="page-head-meta">
          <Button icon={<Monitor size={15}/>} onClick={toggle} aria-pressed={on}>{on ? '退出投屏' : '投屏模式'}</Button>
        </div>
      </div>
      {!features.demoMode ? <p className="notice">演示模式已通过功能开关关闭。已有演示任务仍可在字段分级中只读查看</p>
        : <div className="demo-grid">
          <section className="card demo-card" aria-label="字段级演示">
            <Presentation size={30}/>
            <h2>字段级演示 · 五分钟答辩主线</h2>
            <p>打开合成样例，确认输入列；选中含沙量字段查看标准出处；对比可直接复用的规则和需要核对的记录；完成一次人工复核；最后导出清单并说明自动覆盖率口径。</p>
            <ol className="demo-script">{fieldScript.map((item, index) => <li key={item}><b>{index + 1}</b>{item}</li>)}</ol>
            <ul>{points.map(point => <li key={point}><CheckCircle2 size={16}/>{point}</li>)}</ul>
            <Button type="primary" icon={<Presentation size={15}/>} loading={busy === 'field'} onClick={() => void startFields()}>开始字段演示</Button>
          </section>
          <section className="card demo-card" aria-label="报告级演示">
            <FileText size={30}/>
            <h2>报告级演示 · 聚合并复核</h2>
            <p>从样例字段创建演示报告，查看字段最高级别基线、组合放大、公开服务冲突与脱敏衍生说明、规则版本差异，最后完成报告级复核和导出。</p>
            <ol className="demo-script">{reportGuideSteps.map((step, index) => <li key={step.title}><b>{index + 1}</b>{step.title}</li>)}</ol>
            <p className="muted">演示报告使用演示目录和演示分区的报告规则，与真实任务和项目规则隔离；不依赖外网或模型，模型辅助只回看已存记录</p>
            <Button type="primary" icon={<FileText size={15}/>} loading={busy === 'report'} onClick={() => void startReport()}>开始报告演示</Button>
          </section>
        </div>}
    </div>
  </AppShell>
}
