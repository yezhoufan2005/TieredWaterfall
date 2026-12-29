import { useEffect, useState } from 'react'
import { Button, InputNumber, Segmented, Switch, message } from 'antd'
import { Bot, Save } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useFeatures } from '../app/features'
import { navigate } from '../app/router'
import { EvaluationPanel } from '../evaluation'
import { getEvaluation, getModel, listTasks, saveSettings, type EvaluationState, type ModelSettings, type ModelStatus, type TaskSummary } from '../api'

const number = new Intl.NumberFormat('zh-CN')
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

// 后端返回的日计数起点是 ISO 时间，展示时转成本地时间，避免原始串撑破行宽
function dayStart(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : time.format(date)
}

export function ModelPage() {
  const features = useFeatures()
  const [status, setStatus] = useState<ModelStatus>()
  const [settings, setSettings] = useState<ModelSettings>()
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [evaluation, setEvaluation] = useState<EvaluationState>()
  const [evalError, setEvalError] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, context] = message.useMessage()

  useEffect(() => {
    getModel().then(value => { setStatus(value); setSettings(value.settings) })
      .catch(failure => setError(failure instanceof Error ? failure.message : '模型状态加载失败'))
    listTasks().then(setTasks).catch(() => setTasks([]))
    if (features.evaluationCenter) {
      getEvaluation().then(setEvaluation)
        .catch(failure => setEvalError(failure instanceof Error ? failure.message : '评估摘要加载失败'))
    }
  }, [features.evaluationCenter])

  const dirty = !!settings && !!status && JSON.stringify(settings) !== JSON.stringify(status.settings)

  async function save() {
    if (!settings) return
    setSaving(true)
    try {
      const saved = await saveSettings(settings)
      setStatus(current => current && { ...current, settings: saved })
      setSettings(saved)
      toast.success('模型设置已保存')
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return <AppShell route={{ page: 'model' }} mode={status ? (status.configured ? `模型 ${status.model}` : '模型未配置') : undefined}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>模型与评估</h1><p className="muted">查看模型服务状态、外发模式和调用预算；关闭功能开关时此页仍只读可查</p></div>
      </div>
      {error ? <p className="error" role="alert">{error}</p> : !status || !settings ? <div className="loading-card">正在载入模型状态…</div> : <>
        <section className="card">
          <div className="card-head"><h2><Bot size={18}/>模型服务</h2>
            <span className={`status`} data-status={status.configured ? '已匹配' : '待确认'}>{status.configured ? '已配置' : '未配置'}</span></div>
          {!status.configured && <p className="notice">未配置模型服务。在仓库根目录 .env 中设置 TW_MODEL_BASE_URL、TW_MODEL_API_KEY、TW_MODEL_NAME 后重启后端；不配置时规则主流程仍可运行</p>}
          <dl className="status-list">
            <dt>当前模型</dt><dd>{status.model || '未配置'}</dd>
            <dt>服务地址</dt><dd>{status.host || '未配置'}</dd>
            <dt>提示版本</dt><dd>{status.promptVersion}</dd>
            <dt>今日已用</dt><dd>{number.format(status.usedToday)} token（自 {dayStart(status.dayStart)} 起）</dd>
          </dl>
        </section>
        <section className="card">
          <div className="card-head"><h2>外发与预算</h2><small>保存后对后续新建调用生效</small></div>
          <div className="settings">
            <span>外发模式</span>
            <div>
              <Segmented options={['宽松', '严格']} value={settings.disclosure}
                onChange={value => setSettings({ ...settings, disclosure: value as ModelSettings['disclosure'] })}/>
              {settings.disclosure === '宽松'
                ? <p className="muted">发送输入的表描述、字段描述和同表字段，以及标准摘录和规则术语</p>
                : <ul className="rules">{status.strictRules.map(rule => <li key={rule}>{rule}</li>)}</ul>}
            </div>
            <label htmlFor="budget">调用预算</label>
            <div><Switch id="budget" checked={settings.budgetEnabled} onChange={budgetEnabled => setSettings({ ...settings, budgetEnabled })}/>
              <span className="muted"> {settings.budgetEnabled ? '超出任一预算时停止发起新调用' : '不限预算'}</span></div>
            <label htmlFor="daily">单日预算</label>
            <InputNumber id="daily" min={1000} step={100000} disabled={!settings.budgetEnabled} value={settings.dailyTokens}
              formatter={value => number.format(Number(value))} parser={value => Number(value?.replace(/\D/g, ''))} suffix="token"
              onChange={value => value && setSettings({ ...settings, dailyTokens: value })}/>
            <label htmlFor="task-budget">单任务预算</label>
            <InputNumber id="task-budget" min={1000} step={50000} disabled={!settings.budgetEnabled} value={settings.taskTokens}
              formatter={value => number.format(Number(value))} parser={value => Number(value?.replace(/\D/g, ''))} suffix="token"
              onChange={value => value && setSettings({ ...settings, taskTokens: value })}/>
            <label htmlFor="concurrency">并发请求</label>
            <InputNumber id="concurrency" min={1} max={8} value={settings.concurrency}
              onChange={value => value && setSettings({ ...settings, concurrency: value })}/>
          </div>
          <div className="import-actions">
            <Button type="primary" icon={<Save size={15}/>} disabled={!dirty} loading={saving} onClick={() => void save()}>保存设置</Button>
          </div>
        </section>
        <section className="card">
          <div className="card-head"><h2>任务运行入口</h2><small>从字段任务进入模型建议和批量采纳</small></div>
          {tasks.length ? <div className="table-wrap"><table className="records model-tasks" aria-label="模型任务入口">
            <thead><tr><th>任务</th><th>字段数</th><th></th></tr></thead>
            <tbody>{tasks.slice(0, 5).map(task => <tr key={task.id}>
              <td><b>#{task.id} {task.name}</b></td><td>{task.rows}</td>
              <td><Button size="small" onClick={() => navigate(`/fields/${task.id}`)}>打开字段工作台</Button></td>
            </tr>)}</tbody>
          </table></div> : <div className="empty-state"><p>还没有字段任务，先导入字段清单或使用样例</p>
            <Button onClick={() => navigate('/fields')}>前往字段分级</Button></div>}
        </section>
        {features.evaluationCenter && <section className="card eval-panel">
          <div className="card-head"><h2>本地评估摘要</h2><small>合成基准、模板、人工核对与公开结构</small></div>
          <EvaluationPanel evaluation={evaluation} error={evalError}/>
        </section>}
      </>}
    </div>
  </AppShell>
}
