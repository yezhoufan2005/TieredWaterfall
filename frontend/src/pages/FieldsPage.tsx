import { useState } from 'react'
import { Button, Checkbox, DatePicker, Popconfirm, Select, message } from 'antd'
import { FileSpreadsheet, Sparkles, Trash2, Upload } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useListPage } from '../app/list'
import { navigate } from '../app/router'
import { ImportDialog } from '../features/fields/FieldDialogs'
import { createTask, deleteTask, listTasks, type Field } from '../lib/api'
import { compileSearch, searchCells } from '../lib/search'
import { EmptyState, ListFooter, Loading, SearchInput, StatusTag } from '../components/ui'
import { dateTime as time } from '../lib/format'

const order = ['待确认', '待复核', '已匹配', '已复核'] as const

export function FieldsPage() {
  const list = useListPage(listTasks, '任务加载失败')
  const [status, setStatus] = useState('全部状态')
  const [importing, setImporting] = useState<'file' | 'sample' | null>(() =>
    new URLSearchParams(location.search).get('import') === '1' ? 'file' : null)
  const [busy, setBusy] = useState(false)
  const [toast, context] = message.useMessage()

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

  const removeTasks = (ids: number[]) => list.remove(ids, deleteTask, '字段任务', toast)
  const tasks = list.items
  const checked = list.checked

  const matcher = compileSearch(list.query)
  const visible = (tasks ?? []).filter(task => {
    const matchesQuery = !matcher || matcher(searchCells(`#${task.id}`, task.name, task.catalogVersion))
    const matchesStatus = status === '全部状态' || (task.statuses?.[status] ?? 0) > 0
    return matchesQuery && matchesStatus && list.inRange(task.createdAt)
  })
  const { rows: paged, ids: visibleIds, current, allChecked, someChecked } = list.slice(visible)

  return <AppShell route={{ page: 'fields' }}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>字段任务</h1></div>
        <div className="actions">
          {checked.length > 0 && <Popconfirm title={`删除所选的 ${checked.length} 个字段任务？`} description="任务及复核记录将一并删除，不可恢复"
            okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => void removeTasks(checked)}>
            <Button danger loading={list.deleting} icon={<Trash2 size={15}/>}>删除所选（{checked.length}）</Button>
          </Popconfirm>}
          <Button icon={<Sparkles size={15}/>} onClick={() => setImporting('sample')}>使用样例</Button>
          <Button type="primary" icon={<Upload size={15}/>} onClick={() => setImporting('file')}>导入字段</Button>
        </div>
      </div>
      <section className="card list-card">
        <div className="toolbar listing-toolbar">
          <div className="toolbar-filters">
            <Select className="filter-select" aria-label="按状态筛选" value={status} onChange={value => { setStatus(value); list.resetPage() }}
              options={['全部状态', ...order].map(name => ({ value: name, label: name }))}/>
            <DatePicker.RangePicker className="filter-range" aria-label="按创建时间范围筛选" value={list.range}
              placeholder={['开始日期', '结束日期']} onChange={list.setRange}/>
          </div>
          <SearchInput className="toolbar-search" label="搜索字段任务" placeholder="任务编号、名称或目录版本"
            value={list.query} onChange={list.setQuery}/>
        </div>
        {list.error ? <p className="error" role="alert">{list.error}</p> : !tasks ? <Loading text="正在载入字段任务…"/>
          : !visible.length ? <EmptyState icon={<FileSpreadsheet size={28}/>} title={tasks.length ? '没有符合条件的任务' : '还没有字段任务'}
            action={tasks.length ? <Button onClick={() => { setStatus('全部状态'); list.clearFilters() }}>清除筛选</Button> : undefined}/>
          : <>
            <div className="table-wrap">
              <div className="table-head">
                <table className="records tasks-table fields-table" aria-label="字段任务列表表头">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-rows"/><col className="col-status"/><col className="col-catalog"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <thead><tr>
                    <th className="select-cell"><Checkbox aria-label="选择本页字段任务" checked={allChecked} indeterminate={someChecked}
                      disabled={!visibleIds.length} onChange={e => list.toggleAll(e.target.checked, visibleIds)}/></th>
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
                        onChange={e => list.toggleOne(task.id, e.target.checked)}/>
                    </td>
                    <td><b>#{task.id} {task.name}</b></td>
                    <td>{task.rows}</td>
                    <td><span className="status-list-inline">{order.filter(name => task.statuses[name]).map(name =>
                      <StatusTag key={name} status={name} label={`${name} ${task.statuses[name]}`}/>)}</span></td>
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
            <ListFooter total={visible.length} current={current} pageSize={list.pageSize} changePage={list.changePage}/>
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
