import { useEffect, useState } from 'react'
import { Button, Input, message } from 'antd'
import { FileSpreadsheet, Plus, Presentation, Search, Upload } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { navigate } from '../app/router'
import { ImportDialog } from '../Dialogs'
import { createTask, listTasks, type Field, type TaskSummary } from '../api'
import { samples } from '../samples'

const order = ['待确认', '待复核', '已匹配', '已复核'] as const
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

export function FieldsPage() {
  const [tasks, setTasks] = useState<TaskSummary[]>()
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [importing, setImporting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [toast, context] = message.useMessage()

  useEffect(() => {
    listTasks().then(setTasks).catch(failure => setError(failure instanceof Error ? failure.message : '任务加载失败'))
  }, [])

  async function importFields(fields: Field[], name: string, tendencies: boolean) {
    setBusy(true)
    try {
      const task = await createTask(fields, name, tendencies)
      navigate(`/fields/${task.id}`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '导入失败')
    } finally {
      setBusy(false)
    }
  }

  async function createSample() {
    setBusy(true)
    try {
      const task = await createTask(samples, '')
      navigate(`/fields/${task.id}?guide=0`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '样例创建失败')
    } finally {
      setBusy(false)
    }
  }

  const needle = query.trim().toLowerCase()
  const visible = (tasks ?? []).filter(task => !needle || `#${task.id} ${task.name} ${task.catalogVersion}`.toLowerCase().includes(needle))

  return <AppShell route={{ page: 'fields' }}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>字段分级</h1><p className="muted">导入字段清单，核对业务术语、分类路径与级别建议</p></div>
        <div className="actions">
          <Button icon={<Presentation size={15}/>} loading={busy} onClick={() => void createSample()}>使用样例</Button>
          <Button type="primary" icon={<Upload size={15}/>} onClick={() => setImporting(true)}>导入清单</Button>
        </div>
      </div>
      <section className="card">
        <div className="card-head">
          <h2>字段任务</h2>
          <Input placeholder="搜索任务编号、名称或目录版本" aria-label="搜索字段任务" prefix={<Search size={15}/>}
            allowClear value={query} onChange={event => setQuery(event.target.value)} style={{ maxWidth: 300 }}/>
        </div>
        {error ? <p className="error" role="alert">{error}</p> : !tasks ? <div className="loading-card">正在载入字段任务…</div>
          : !visible.length ? <div className="empty-state">
            <FileSpreadsheet size={28}/>
            <p>{tasks.length ? '没有匹配的任务' : '还没有字段任务'}</p>
            {!tasks.length && <Button type="primary" icon={<Plus size={15}/>} onClick={() => setImporting(true)}>导入字段清单</Button>}
          </div>
          : <div className="table-wrap">
            <table className="records" aria-label="字段任务列表">
              <thead><tr><th>任务</th><th>字段数与状态</th><th>目录版本</th><th>创建时间</th><th></th></tr></thead>
              <tbody>{visible.map(task => <tr key={task.id}>
                <td><b>#{task.id} {task.name}</b></td>
                <td>{task.rows} 个<br/><small>{order.filter(name => task.statuses[name]).map(name => `${name} ${task.statuses[name]}`).join(' · ') || '暂无状态'}</small></td>
                <td><small className="code">{task.catalogVersion}</small></td>
                <td><small>{task.createdAt ? time.format(new Date(task.createdAt)) : '未记录'}</small></td>
                <td><Button size="small" onClick={() => navigate(`/fields/${task.id}`)}>打开</Button></td>
              </tr>)}</tbody>
            </table>
          </div>}
      </section>
    </div>
    {importing && <ImportDialog busy={busy} close={() => { if (!busy) setImporting(false) }}
      load={(fields, name, tendencies) => { void importFields(fields, name, tendencies) }}/>}
  </AppShell>
}
