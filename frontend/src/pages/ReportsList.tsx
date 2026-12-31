import { useState } from 'react'
import { Button, Checkbox, DatePicker, Popconfirm, Select, message } from 'antd'
import { FilePlus2, FileText, Sparkles, Trash2 } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { useListPage } from '../app/list'
import { navigate } from '../app/router'
import { createReport, deleteReport, listReports } from '../lib/api'
import { CreateReportDialog } from '../features/reports/ReportDialogs'
import type { ReportDialog } from '../features/reports/shared'
import { samples } from '../lib/samples'
import { compileSearch, searchCells } from '../lib/search'
import { EmptyState, ListFooter, Loading, SearchInput, StatusTag } from '../components/ui'
import { dateTime as time } from '../lib/format'

const statusOrder = ['待复核', '待确认', '已匹配', '已复核'] as const
type StatusFilter = '全部状态' | (typeof statusOrder)[number]

// 报告任务列表：与字段任务列表共用工具栏、表格与筛选样式，点击行进入报告工作台
export function ReportsPage() {
  const list = useListPage(listReports, '报告加载失败')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<ReportDialog | 'sample' | undefined>(() => new URLSearchParams(location.search).get('create') === '1' ? 'create' : undefined)
  // 旧链接 /reports?task=编号 新建报告时预选该字段任务
  const [presetTask] = useState<number | undefined>(() => {
    const value = Number(new URLSearchParams(location.search).get('task'))
    return Number.isInteger(value) && value > 0 ? value : undefined
  })
  const closeCreate = () => {
    if (busy) return
    setDialog(undefined)
    // 清理 ?create=1 或旧链接 ?task= 参数，避免关闭弹窗后刷新再次弹出
    if (location.search) history.replaceState(null, '', '/reports')
  }
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('全部状态')
  const [typeFilter, setTypeFilter] = useState('全部类型')
  const [toast, context] = message.useMessage()

  const removeReports = (ids: number[]) => list.remove(ids, deleteReport, '报告任务', toast)
  const reports = list.items
  const checked = list.checked

  const types = Array.from(new Set((reports ?? []).map(item => item.reportType).filter(Boolean))) as string[]
  const matcher = compileSearch(list.query)
  const visible = (reports ?? []).filter(item => {
    if (statusFilter !== '全部状态' && item.status !== statusFilter) return false
    if (typeFilter !== '全部类型' && (item.reportType || '未填写') !== typeFilter) return false
    return list.inRange(item.createdAt)
      && (!matcher || matcher(searchCells(`#${item.id}`, item.name, item.reportType, item.path, item.status)))
  })
  const { rows: paged, ids: visibleIds, current, allChecked, someChecked } = list.slice(visible)

  return <AppShell route={{ page: 'reports' }}>
    {context}
    <div className="page">
      <div className="page-head">
        <div><h1>报告任务</h1></div>
        <div className="actions">
          {checked.length > 0 && <Popconfirm title={`删除所选的 ${checked.length} 个报告任务？`} description="报告及解析记录将一并删除，不可恢复"
            okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => void removeReports(checked)}>
            <Button danger loading={list.deleting} icon={<Trash2 size={15}/>}>删除所选（{checked.length}）</Button>
          </Popconfirm>}
          <Button icon={<Sparkles size={15}/>} onClick={() => setDialog('sample')}>使用样例</Button>
          <Button type="primary" icon={<FilePlus2 size={15}/>} onClick={() => setDialog('create')}>新建报告任务</Button>
        </div>
      </div>
      <section className="card list-card">
        <div className="toolbar listing-toolbar">
          <div className="toolbar-filters">
            <Select className="filter-select" aria-label="按状态筛选" value={statusFilter} onChange={value => { setStatusFilter(value); list.resetPage() }}
              options={['全部状态', ...statusOrder].map(name => ({ value: name, label: name }))}/>
            <Select className="filter-select" aria-label="按类型筛选" value={typeFilter} onChange={value => { setTypeFilter(value); list.resetPage() }}
              options={['全部类型', ...types, ...((reports ?? []).some(item => !item.reportType) ? ['未填写'] : [])].map(name => ({ value: name, label: name }))}/>
            <DatePicker.RangePicker className="filter-range" aria-label="按创建时间范围筛选" value={list.range}
              placeholder={['开始日期', '结束日期']} onChange={list.setRange}/>
          </div>
          <SearchInput className="toolbar-search" label="搜索报告" placeholder="报告名称、类型或路径"
            value={list.query} onChange={list.setQuery}/>
        </div>
        {list.error ? <p className="error" role="alert">{list.error}</p> : !reports ? <Loading text="正在载入报告任务…"/>
          : !visible.length ? <EmptyState icon={<FileText size={28}/>} title={reports.length ? '没有符合条件的报告' : '还没有报告任务'}
            action={!reports.length
              ? <Button type="primary" icon={<FilePlus2 size={15}/>} onClick={() => setDialog('create')}>新建报告任务</Button>
              : <Button onClick={() => { setStatusFilter('全部状态'); setTypeFilter('全部类型'); list.clearFilters() }}>清除筛选</Button>}/>
          : <>
            <div className="table-wrap">
              <div className="table-head">
                <table className="records tasks-table report-table" aria-label="报告任务列表表头">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-type"/><col className="col-grade"/><col className="col-version"/><col className="col-state"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <thead><tr>
                    <th className="select-cell"><Checkbox aria-label="选择本页报告" checked={allChecked} indeterminate={someChecked}
                      disabled={!visibleIds.length} onChange={e => list.toggleAll(e.target.checked, visibleIds)}/></th>
                    <th>报告</th><th>类型</th><th>级别</th><th>版本</th><th>状态</th><th>创建时间</th><th></th>
                  </tr></thead>
                </table>
              </div>
              <div className="table-body">
                <table className="records tasks-table report-table" aria-label="报告任务列表">
                  <colgroup><col className="col-select"/><col className="col-main"/><col className="col-type"/><col className="col-grade"/><col className="col-version"/><col className="col-state"/><col className="col-time"/><col className="col-action"/></colgroup>
                  <tbody>{paged.map(item => <tr key={item.id} aria-selected={checked.includes(item.id)} onClick={() => navigate(`/reports/${item.id}`)}>
                    <td className="select-cell" onClick={event => event.stopPropagation()}>
                      <Checkbox aria-label={`选择报告 ${item.name}`} checked={checked.includes(item.id)}
                        onChange={e => list.toggleOne(item.id, e.target.checked)}/>
                    </td>
                    <td><b>#{item.id} {item.name}</b><span className="muted report-path">{item.path || '未形成主路径'}</span></td>
                    <td>{item.reportType || '–'}</td>
                    <td>{item.grade ? `${item.grade} 级` : '–'}</td>
                    <td><span className="report-version">v{item.version}</span>{item.pendingRows > 0 && <small className="report-pending">待核对 {item.pendingRows} 项</small>}</td>
                    <td><StatusTag status={item.status}/></td>
                    <td><small>{item.createdAt ? time.format(new Date(item.createdAt)) : '未记录'}</small></td>
                    <td onClick={event => event.stopPropagation()}>
                      <Popconfirm title="删除该报告任务？" description="报告及解析记录将一并删除，不可恢复" okText="删除" cancelText="取消"
                        okButtonProps={{ danger: true }} onConfirm={() => void removeReports([item.id])}>
                        <Button size="small" danger type="text" icon={<Trash2 size={14}/>} aria-label={`删除报告 #${item.id}`}>删除</Button>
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
    {(dialog === 'create' || dialog === 'sample') && <CreateReportDialog busy={busy} sample={dialog === 'sample'}
      taskId={dialog === 'create' ? presetTask : undefined}
      close={closeCreate}
      save={(name, selectedTask, meta, templateId, sample) => {
        setBusy(true)
        const body = sample
          ? { name, fields: samples, metadata: meta, templateId, demo: true, tendencies: false }
          : { name, taskId: selectedTask, metadata: meta, templateId, demo: false, tendencies: false }
        createReport(body)
          .then(created => { setDialog(undefined); navigate(`/reports/${created.id}${sample ? '?guide=0' : ''}`) })
          .catch(e => toast.error(e instanceof Error ? e.message : '新建报告任务失败'))
          .finally(() => setBusy(false))
      }}/>}
  </AppShell>
}