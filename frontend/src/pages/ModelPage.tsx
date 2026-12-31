import { useEffect, useState } from 'react'
import { Button, Input, InputNumber, Modal, Segmented, Switch, message } from 'antd'
import { Bot, Send, Save, Settings } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useRefresh } from '../app/refresh'
import { useFeatures } from '../app/features'
import { navigate } from '../app/router'
import { dialogGuard, DialogActions } from '../components/dialog'
import { EvaluationPanel } from '../features/evaluation/EvaluationPanels'
import { getEvaluation, getModel, saveModelConfig, saveSettings, type EvaluationState, type ModelSettings, type ModelStatus } from '../lib/api'
import { FieldLabel, Loading } from '../components/ui'
import { count as number, dateTime as time } from '../lib/format'


// 后端返回的日计数起点是 ISO 时间，展示时转成本地时间，避免原始串撑破行宽
function dayStart(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : time.format(date)
}

// 模型服务配置弹窗：密钥不回显，留空表示沿用已保存的密钥
function ModelConfigDialog({ status, close, saved }: {
  status: ModelStatus
  close: () => void
  saved: (next: ModelStatus) => void
}) {
  const initial = { baseUrl: status.baseUrl, model: status.model, apiKey: '', proxy: status.proxy ?? '' }
  const [form, setForm] = useState(initial)
  const [saving, setSaving] = useState(false)
  const [toast, context] = message.useMessage()
  const dirty = form.baseUrl.trim() !== initial.baseUrl || form.model.trim() !== initial.model
    || !!form.apiKey.trim() || form.proxy.trim() !== initial.proxy
  const valid = form.baseUrl.trim().startsWith('http') && form.model.trim()
    && (!!status.configured || !!form.apiKey.trim())
  async function submit() {
    setSaving(true)
    try {
      const next = await saveModelConfig({
        baseUrl: form.baseUrl.trim(),
        model: form.model.trim(),
        apiKey: form.apiKey.trim(),
        proxy: form.proxy.trim(),
      })
      saved(next)
      close()
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }
  return <Modal centered open title="修改模型服务" width={560} wrapClassName="form-modal" confirmLoading={saving}
    onCancel={close} {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? () => setForm(initial) : undefined}><OkBtn/></DialogActions>}
    okText="保存配置" okButtonProps={{ disabled: !valid }} onOk={() => void submit()}>
    <div className="report-form">
      <FieldLabel label="服务地址" required help="模型服务方的 OpenAI 兼容接口地址，以 http:// 或 https:// 开头">
        <Input value={form.baseUrl} placeholder="https://api.example.com"
          onChange={e => setForm({ ...form, baseUrl: e.target.value })} maxLength={500}/></FieldLabel>
      <FieldLabel label="模型名称" required>
        <Input value={form.model} placeholder="例如：deepseek-chat"
          onChange={e => setForm({ ...form, model: e.target.value })} maxLength={200}/></FieldLabel>
      <FieldLabel label="API Key" required={!status.configured} help="服务方提供的密钥；新填写会覆盖已保存的密钥，留空则沿用">
        <Input.Password value={form.apiKey} autoComplete="off"
          placeholder={status.configured ? '留空表示沿用已保存的密钥' : '填写服务方的 API Key'}
          onChange={e => setForm({ ...form, apiKey: e.target.value })} maxLength={500}/></FieldLabel>
      <FieldLabel label="网络代理" help="本机访问模型服务需要经过代理时填写；不需要代理时留空">
        <Input value={form.proxy} placeholder="例如：http://127.0.0.1:7890"
          onChange={e => setForm({ ...form, proxy: e.target.value })} maxLength={500}/></FieldLabel>
    </div>
    <p className="muted">保存后对本机后续新发起的模型调用生效；密钥只存在本机数据库，不回显、不写日志</p>
    {context}
  </Modal>
}

export function ModelPage({ tab = 'service' }: { tab?: string }) {
  const features = useFeatures()
  const [status, setStatus] = useState<ModelStatus>()
  const [settings, setSettings] = useState<ModelSettings>()
  const [evaluation, setEvaluation] = useState<EvaluationState>()
  const [evalError, setEvalError] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [editing, setEditing] = useState(false)
  const [toast, context] = message.useMessage()
  const [reload, setReload] = useState(0)
  useRefresh(() => setReload(value => value + 1))

  useEffect(() => {
    getModel().then(value => {
      setError('')
      setStatus(value)
      setSettings(current => current && JSON.stringify(current) !== JSON.stringify(status?.settings) ? current : value.settings)
    })
      .catch(failure => setError(failure instanceof Error ? failure.message : '模型状态加载失败'))
    if (features.evaluationCenter) {
      getEvaluation().then(setEvaluation)
        .catch(failure => setEvalError(failure instanceof Error ? failure.message : '评估摘要加载失败'))
    }
  }, [features.evaluationCenter, reload]) // eslint-disable-line react-hooks/exhaustive-deps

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

  const label = tab === 'evaluation' ? '评估摘要' : '模型服务'
  return <AppShell route={{ page: 'model', tab }} crumbs={[{ label: '模型与评估', to: '/model/service' }, { label }]}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>模型与评估</h1></div>
        <div className="actions">
          <Segmented value={label} options={['模型服务', '评估摘要']}
            onChange={value => navigate(value === '模型服务' ? '/model/service' : '/model/evaluation')}/>
        </div>
      </div>
      {tab === 'service' ? (error ? <p className="error" role="alert">{error}</p> : !status || !settings ? <Loading text="正在载入模型状态…"/> : <>
        <section className="card">
          <div className="card-head">
            <h2><Bot size={18}/>模型服务</h2>
            <div className="actions">
              <Button icon={<Settings size={15}/>} onClick={() => setEditing(true)}>修改配置</Button>
            </div>
          </div>
          {!status.configured && <p className="notice">未配置模型服务。可在“修改配置”中填写服务地址、模型和 API Key，或在仓库根目录 .env 中设置 TW_MODEL_BASE_URL、TW_MODEL_API_KEY、TW_MODEL_NAME 后重启后端；不配置时规则主流程仍可运行</p>}
          <dl className="status-list">
            <dt>当前模型</dt><dd>{status.model || '未配置'}</dd>
            <dt>服务地址</dt><dd>{status.host || '未配置'}</dd>
            <dt>提示版本</dt><dd>{status.promptVersion}</dd>
            <dt>今日已用</dt><dd>{number.format(status.usedToday)} token（自 {dayStart(status.dayStart)} 起）</dd>
          </dl>
        </section>
        <section className="card">
          <div className="card-head">
            <h2><Send size={18}/>外发与预算</h2>
            <div className="actions">
              <Button type="primary" icon={<Save size={15}/>} disabled={!dirty} loading={saving} onClick={() => void save()}>保存设置</Button>
            </div>
          </div>
          <div className="settings">
            <label htmlFor="disclosure">外发模式</label>
            <div>
              <Segmented<ModelSettings['disclosure']> id="disclosure" options={['宽松', '严格']} value={settings.disclosure}
                onChange={value => setSettings({ ...settings, disclosure: value })}/>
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
        </section>
        {editing && <ModelConfigDialog status={status} close={() => setEditing(false)}
          saved={next => { setStatus(next); setSettings(next.settings); toast.success('模型服务已更新') }}/>}
      </>) : <section className="card eval-panel">
        <div className="card-head"><h2>本地评估摘要</h2><small>合成基准、模板、人工核对与公开结构</small></div>
        <EvaluationPanel evaluation={evaluation} error={evalError}/>
      </section>}
    </div>
  </AppShell>
}
