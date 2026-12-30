import { useEffect, useMemo, useState } from 'react'
import { Modal } from 'antd'
import { Bot, BookOpen, FileText, LayoutDashboard, Search, Table2 } from 'lucide-react'
import { EmptyState, SearchInput } from '../ui'
import { listReports, listTasks, type ReportSummary, type TaskSummary } from '../api'
import { navigate } from './router'
import { compileSearch, searchCells } from '../search'

const pages = [
  { label: '工作台', to: '/', icon: LayoutDashboard },
  { label: '字段任务', to: '/fields', icon: Table2 },
  { label: '报告任务', to: '/reports', icon: FileText },
  { label: '标准与规则', to: '/rules/catalog', icon: BookOpen },
  { label: '模型与评估', to: '/model/service', icon: Bot },
]

// 命令面板默认由功能开关关闭，仅提供页面跳转与最近任务/报告入口，不做复杂命令
export function CommandPalette({ open, close }: { open: boolean; close: () => void }) {
  const [query, setQuery] = useState('')
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [reports, setReports] = useState<ReportSummary[]>([])

  useEffect(() => {
    if (!open) return
    listTasks(20).then(setTasks).catch(() => {})
    listReports().then(setReports).catch(() => {})
  }, [open])

  const matcher = compileSearch(query)
  const options = useMemo(() => {
    const items = [
      ...pages.map(page => ({ label: page.label, hint: '页面', to: page.to, icon: page.icon })),
      ...tasks.map(task => ({ label: `#${task.id} ${task.name}`, hint: '字段任务', to: `/fields/${task.id}`, icon: Table2 })),
      ...reports.map(report => ({ label: `#${report.id} ${report.name}`, hint: '报告', to: `/reports/${report.id}`, icon: FileText })),
    ]
    return matcher ? items.filter(item => matcher(searchCells(item.label, item.hint))) : items.slice(0, 12)
  }, [matcher, tasks, reports])

  function go(to: string) {
    close()
    setQuery('')
    navigate(to)
  }

  return <Modal centered open={open} title="命令面板" footer={null} onCancel={close} width={520} afterOpenChange={visible => {
    if (!visible) setQuery('')
  }}>
    <SearchInput className="palette-search" label="搜索页面、任务或报告" placeholder="页面、任务或报告" autoFocus
      value={query} onChange={setQuery}
      onKeyDown={event => {
        if (event.key === 'Enter' && options[0]) go(options[0].to)
      }}/>
    {options.length === 0
      ? <EmptyState icon={<Search size={24}/>} title="没有匹配项"/>
      : <ul className="palette-list" role="listbox" aria-label="命令">
        {options.map(option => <li key={`${option.hint}-${option.to}-${option.label}`}>
          <button type="button" onClick={() => go(option.to)}>
            <option.icon size={16}/><span>{option.label}</span><small>{option.hint}</small>
          </button>
        </li>)}
      </ul>}
  </Modal>
}
