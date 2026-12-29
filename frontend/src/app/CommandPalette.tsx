import { useEffect, useMemo, useState } from 'react'
import { Modal } from 'antd'
import { Bot, BookOpen, FileText, History, LayoutDashboard, Presentation, Search, Table2 } from 'lucide-react'
import { listReports, listTasks, type ReportSummary, type TaskSummary } from '../api'
import { navigate } from './router'

const pages = [
  { label: '工作台', to: '/', icon: LayoutDashboard },
  { label: '字段分级', to: '/fields', icon: Table2 },
  { label: '报告分级', to: '/reports', icon: FileText },
  { label: '标准与规则', to: '/rules', icon: BookOpen },
  { label: '模型与评估', to: '/model', icon: Bot },
  { label: '任务历史', to: '/history', icon: History },
  { label: '演示模式', to: '/demo', icon: Presentation },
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

  const q = query.trim().toLowerCase()
  const options = useMemo(() => {
    const items = [
      ...pages.map(page => ({ label: page.label, hint: '页面', to: page.to, icon: page.icon })),
      ...tasks.map(task => ({ label: `#${task.id} ${task.name}`, hint: '字段任务', to: `/fields/${task.id}`, icon: Table2 })),
      ...reports.map(report => ({ label: `#${report.id} ${report.name}`, hint: '报告', to: `/reports/${report.id}`, icon: FileText })),
    ]
    return q ? items.filter(item => `${item.label} ${item.hint}`.toLowerCase().includes(q)) : items.slice(0, 12)
  }, [q, tasks, reports])

  function go(to: string) {
    close()
    setQuery('')
    navigate(to)
  }

  return <Modal open={open} title="命令面板" footer={null} onCancel={close} width={520} afterOpenChange={visible => {
    if (!visible) setQuery('')
  }}>
    <div className="palette-input">
      <Search size={16}/>
      <input autoFocus aria-label="搜索页面、任务或报告" placeholder="搜索页面、任务或报告"
        value={query} onChange={e => setQuery(e.target.value)}
        onKeyDown={event => {
          if (event.key === 'Enter' && options[0]) go(options[0].to)
        }}/>
    </div>
    {options.length === 0
      ? <p className="empty">没有匹配项</p>
      : <ul className="palette-list" role="listbox" aria-label="命令">
        {options.map(option => <li key={`${option.hint}-${option.to}-${option.label}`}>
          <button type="button" onClick={() => go(option.to)}>
            <option.icon size={16}/><span>{option.label}</span><small>{option.hint}</small>
          </button>
        </li>)}
      </ul>}
  </Modal>
}
