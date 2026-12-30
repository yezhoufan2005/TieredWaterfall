import { useEffect, useState } from 'react'
import { Button, Checkbox, DatePicker, Pagination, Popconfirm, Select, message } from 'antd'
import { FileSpreadsheet, Sparkles, Trash2, Upload } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useRefresh } from '../app/refresh'
import { navigate } from '../app/router'
import { ImportDialog } from '../Dialogs'
import { createTask, deleteTask, listTasks, type Field, type TaskSummary } from '../api'
import { compileSearch, searchCells } from '../search'
import { EmptyState, Loading, SearchInput } from '../ui'

const order = ['待确认', '待复核', '已匹配', '已复核'] as const
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })
type RangeValue = React.ComponentProps<typeof DatePicker.RangePicker>['value']

export function FieldsPage() {
  const [tasks, setTasks] = useState<TaskSummary[]>()
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('全部状态')
  const [timeFilter, setTimeFilter] = useState<RangeValue>(null)
  const [checked, setChecked] = useState<number[]>([])
  const [importing, setImporting] = useState<'file' | 'sample' | null>(() =>
    new URLSearchParams(location.search).get('import') === '1' ? 'file' : null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [busy, setBusy] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [toast, context] = message.useMessage()

  function reload() {
    listTasks().then(items => {
      setTasks(items)
      setChecked(current => current.filter(id => items.some(item => item.id === id)))
    }).catch(failure => setError(failure instanceof Error ? failure.message : '任务加载失败'))
  }
  useRefresh(reload)
  useEffect(reload, [])

  async function importFields(fields: Field[], name: string, tendencies: boolean, sample = false) {
    setBusy(true)
    try {
      // 样例不传名称，由后端按演示目录创建任务并启用演示引导
      const task = await createTask(fields, sample ? '' : name, tendencies)
      navigate(`/fields/${task.id}${sample ? '?guide=0' : ''}`)
    } catch (failure) {
      toast.error(failure instanceof Error ? failure.message : '导入失败')
    } finally {
      setBusy(false)
    }
  }

  async function removeTasks(ids: number[]) {
    if (!ids.length) return
    setDeleting(true)
    const results = await Promise.allSettled(ids.map(id => deleteTask(id)))
    const failed = results.filter((item): item is PromiseRejectedResult => item.status === 'rejected')
    setChecked(current => current.filter(id => !ids.includes(id)))
    reload()
    if (failed.length) {
      toast.error(`删除失败 ${failed.length} 个：${failed[0].reason instanceof Error ? failed[0].reason.message : '请求失败'}`)
    } else {
      toast.success(ids.length > 1 ? `已删除 ${ids.length} 个字段任务` : '已删除字段任务')
    }
    setDeleting(false)
  }

  const matcher = compileSearch(query)
  const rangeStart = timeFilter?.[0]?.startOf('day').valueOf()
  const rangeEnd = timeFilter?.[1]?.endOf('day').valueOf()
  const visible = (tasks ?? []).filter(task => {
    const matchesQuery = !matcher || matcher(searchCells(`#${task.id}`, task.name, task.catalogVersion))
    const matchesStatus = status === '全部状态' || (task.statuses?.[status] ?? 0) > 0
    if (rangeStart !== undefined && rangeEnd !== undefined && task.createdAt) {
      const created = new Date(task.createdAt).getTime()
      if (created < rangeStart || created > rangeEnd) return false
    }
    return matchesQuery && matchesStatus
  })
  const pages = Math.max(1, Math.ceil(visible.length / pageSize))
  const current = Math.min(page, pages)
  const paged = visible.slice((current - 1) * pageSize, current * pageSize)
  const visibleIds = paged.map(task => task.id)
  const allChecked = visibleIds.length > 0 && visibleIds.every(id => checked.includes(id))
  const someChecked = !allChecked && visibleIds.some(id => checked.includes(id))
  function toggleAll(next: boolean) {
    setChecked(current => next ? Array.from(new Set([...current, ...visibleIds])) : current.filter(id => !visibleIds.includes(id)))
  }
  function toggleOne(id: number, next: boolean) {
    setChecked(current => next ? [...current, id] : current.filter(item => item !== id))
  }

  return <AppShell route={{ page: 'fields' }}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>字段任务</h1></div>
        <div className="actions">
          {checked.length > 0 && <Popconfirm title={`删除所选的 ${checked.length} 个字段任务？`} description="任务及复核记录将一并删除，不可恢复"
            okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => void removeTasks(checked)}>
            <Button danger loading={deleting} icon={<Trash2 size={15}/>}>删除所选（{checked.length}）</Button>
          </Popconfirm>}
          <Button icon={<Sparkles size={15}/>} onClick={() => setImporting('sample')}>使用样例</Button>
          <Button type="primary" icon={<Upload size={15}/>} onClick={() => setImporting('file')}>导入字段</Button>
        </div>
      </div>
      <section className="card list-card">
        <div className="toolbar listing-toolbar">
          <div className="toolbar-filters">
            <Select className="filter-select" aria-label="按状态筛选" value={status} onChange={value => { setStatus(value); setPage(1) }}
              options={['全部状态', ...order].map(name => ({ value: name, label: name }))}/>
            <DatePicker.RangePicker className="filter-range" aria-label="按创建时间范围筛选" value={timeFilter}
              placeholder={['开始日期', '结束日期']} onChange={value => { setTimeFilter(value); setPage(1) }}/>
          </div>
          <SearchInput className="toolbar-search" label="搜索字段任务" placeholder="任务编号、名称或目录版本"
            value={query} onChange={value => { setQuery(value); setPage(1) }}/>
        </div>
        {error ? <p className="error" role="alert">{error}</p> : !tasks ? <Loading text="正在载入字段任务…"/>
          : !visible.length ? <EmptyState icon={<FileSpreadsheet size={28}/>} title={tasks.length ? '没有符合条件的任务' : '还没有字段任务'}
            action={!tasks.length
              ? <Button type="primary" icon={<Upload size={15}/>} onClick={() => setImporting('file')}>导入字段</Button>
              : <Button onClick={() => { setStatus('全部状态'); setTimeFilter(null); setQuery(''); setPage(1) }}>清除筛选</Button>}/>
          : <>
            <div className="table-wrap">
              <div className="table-head">
                <table className="records tasks-table fields-table" aria-label="字段任务列表表头">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-rows"/><col className="col-status"/><col className="col-catalog"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <thead><tr>
                    <th className="select-cell"><Checkbox aria-label="选择本页字段任务" checked={allChecked} indeterminate={someChecked}
                      disabled={!visibleIds.length} onChange={e => toggleAll(e.target.checked)}/></th>
                    <th>任务</th><th>字段数</th><th>状态分布</th><th>目录版本</th><th>创建时间</th><th></th>
                  </tr></thead>
                </table>
              </div>
              <div className="table-body">
                <table className="records tasks-table fields-table" aria-label="字段任务列表">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-rows"/><col className="col-status"/><col className="col-catalog"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <tbody>{paged.map(task => <tr key={task.id} aria-selected={checked.includes(task.id)} onClick={() => navigate(`/fields/${task.id}`)}>
                    <td className="select-cell" onClick={event => event.stopPropagation()}>
                      <Checkbox aria-label={`选择任务 #${task.id}`} checked={checked.includes(task.id)}
                        onChange={e => toggleOne(task.id, e.target.checked)}/>
                    </td>
                    <td><b>#{task.id} {task.name}</b></td>
                    <td>{task.rows}</td>
                    <td><span className="status-list-inline">{order.filter(name => task.statuses[name]).map(name =>
                      <span className="status" data-status={name} key={name}>{name} {task.statuses[name]}</span>)}</span></td>
                    <td><small className="code">{task.catalogVersion}</small></td>
                    <td><small>{task.createdAt ? time.format(new Date(task.createdAt)) : '未记录'}</small></td>
                    <td onClick={event => event.stopPropagation()}>
                      <Popconfirm title="删除该字段任务？" description="任务及复核记录将一并删除，不可恢复" okText="删除" cancelText="取消"
                        okButtonProps={{danger: true}} onConfirm={() => void removeTasks([task.id])}>
                        <Button size="small" danger type="text" icon={<Trash2 size={14}/>} aria-label={`删除任务 #${task.id}`}>删除</Button>
                      </Popconfirm>
                    </td>
                  </tr>)}</tbody>
                </table>
              </div>
            </div>
            <div className="catalog-tools list-footer">
              <small>共 {visible.length} 条</small>
              <Pagination showSizeChanger pageSizeOptions={[10, 20, 50]} pageSize={pageSize} current={current}
                total={visible.length} onChange={(next, size) => { setPage(size !== pageSize ? 1 : next); setPageSize(size) }}/>
            </div>
          </>}
      </section>
    </div>
    {importing && <ImportDialog busy={busy} initialSample={importing === 'sample'} close={() => {
      if (busy) return
      setImporting(null)
      if (new URLSearchParams(location.search).has('import')) history.replaceState(null, '', '/fields')
    }} load={(fields, name, tendencies) => { void importFields(fields, name, tendencies, importing === 'sample') }}/>}
  </AppShell>
}
