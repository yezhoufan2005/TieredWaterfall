import { useEffect, useState, type ReactNode } from 'react'
import { Command, Bot, BookOpen, FileText, History, LayoutDashboard, Presentation, Table2, Waves } from 'lucide-react'
import { CommandPalette } from './CommandPalette'
import { useFeatures } from './features'
import { navigate, type Route } from './router'

const items = [
  { page: 'home', to: '/', label: '工作台', icon: LayoutDashboard },
  { page: 'fields', to: '/fields', label: '字段分级', icon: Table2 },
  { page: 'reports', to: '/reports', label: '报告分级', icon: FileText },
  { page: 'rules', to: '/rules', label: '标准与规则', icon: BookOpen },
  { page: 'model', to: '/model', label: '模型与评估', icon: Bot },
  { page: 'history', to: '/history', label: '任务历史', icon: History },
  { page: 'demo', to: '/demo', label: '演示模式', icon: Presentation },
] as const

function currentPage(route: Route) {
  if (route.page === 'field') return 'fields'
  if (route.page === 'report') return 'reports'
  return route.page
}

export function AppShell({ route, mode, children }: {
  route: Route
  mode?: ReactNode
  children: ReactNode
}) {
  const features = useFeatures()
  const [palette, setPalette] = useState(false)
  const active = currentPage(route)
  useEffect(() => {
    if (!features.commandPalette) return
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPalette(open => !open)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [features.commandPalette])
  const visible = items.filter(item =>
    !(item.page === 'model' && !features.evaluationCenter)
    && !(item.page === 'demo' && !features.demoMode))
  return <div className="app-shell">
    <aside className="sidebar" aria-label="主导航">
      <a className="sidebar-brand" href="/" onClick={event => { event.preventDefault(); navigate('/') }}>
        <Waves size={24} strokeWidth={2.5}/><span>TieredWaterfall</span>
      </a>
      <nav className="nav-list">
        {visible.map(({ page, to, label, icon: Icon }) => <a key={page} href={to}
          className={`nav-item${active === page ? ' active' : ''}`}
          aria-current={active === page ? 'page' : undefined}
          onClick={event => { event.preventDefault(); navigate(to) }}>
          <Icon size={17}/><span>{label}</span>
        </a>)}
      </nav>
      <div className="sidebar-foot">水利数据分类分级工作台<br/><small>本地单机 · 数据仅存本机</small></div>
    </aside>
    <div className="shell-main">
      <header className="topbar">
        <div className="topbar-title">
          <span className="product">水利数据分类分级工作台</span>
          {mode && <span className="mode">{mode}</span>}
        </div>
        <div className="topbar-tools">
          {features.commandPalette && <button type="button" className="palette-trigger" onClick={() => setPalette(true)}>
            <Command size={14}/><span>命令</span><kbd>⌘K</kbd>
          </button>}
          <span className="offline-hint">本机数据</span>
        </div>
      </header>
      <div className="shell-content">{children}</div>
    </div>
    {features.commandPalette && <CommandPalette open={palette} close={() => setPalette(false)}/>}
  </div>
}
