import { useState } from 'react'
import { Button, message } from 'antd'
import { CheckCircle2, Presentation } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useFeatures } from '../app/features'
import { navigate } from '../app/router'
import { createTask } from '../api'
import { samples } from '../samples'

const points = [
  '使用合成样例，不包含真实材料或真实凭据',
  '按标准规则给出可解释的术语、分类路径和级别',
  '演示引导逐步定位关键词段，展示证据与人工复核边界',
  '断网时仍可运行规则、查看历史与导出结果',
]

export function DemoPage() {
  const features = useFeatures()
  const [busy, setBusy] = useState(false)
  const [toast, context] = message.useMessage()

  async function start() {
    setBusy(true)
    try {
      const task = await createTask(samples, '')
      navigate(`/fields/${task.id}?guide=0`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '演示任务创建失败')
    } finally {
      setBusy(false)
    }
  }

  return <AppShell route={{ page: 'demo' }} mode="演示目录">
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>演示模式</h1><p className="muted">用合成样例和步骤引导说明系统如何依据标准规则判定，并明确人机边界</p></div>
      </div>
      {!features.demoMode ? <p className="notice">演示模式已通过功能开关关闭。已有演示任务仍可在字段分级中只读查看</p>
        : <section className="card demo-card">
          <Presentation size={30}/>
          <h2>五分钟答辩主线</h2>
          <p>打开合成样例，确认输入列；选中含沙量字段查看标准出处；对比可直接复用的规则和需要核对的记录；完成一次人工复核；最后导出清单并说明自动覆盖率口径。</p>
          <ul>{points.map(point => <li key={point}><CheckCircle2 size={16}/>{point}</li>)}</ul>
          <Button type="primary" icon={<Presentation size={15}/>} loading={busy} onClick={() => void start()}>开始字段演示</Button>
          <p className="muted">报告级演示入口将在阶段 5 联动答辩脚本补充</p>
        </section>}
    </div>
  </AppShell>
}
