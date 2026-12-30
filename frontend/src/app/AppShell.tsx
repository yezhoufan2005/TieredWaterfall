import { useEffect, useState, type ReactNode } from 'react'
import { Command, ChevronRight } from 'lucide-react'
import { CommandPalette } from './CommandPalette'
import { useFeatures } from './features'
import { NAV_ITEMS, visibleNav } from './navigation'
import { navigate, type Route } from './router'

function currentPage(route: Route) {
  if (route.page === 'field') return 'fields'
  if (route.page === 'report') return 'reports'
  return route.page
}

type Crumb = { label: string; to?: string }


export function AppShell({ route, crumbs, children }: {
  route: Route
  crumbs?: Crumb[]
  children: ReactNode
}) {
  const features = useFeatures()
  const [palette, setPalette] = useState(false)
  const active = currentPage(route)
  const path: Crumb[] = crumbs ?? NAV_ITEMS.filter(item => item.page === active).map(item => ({ label: item.label }))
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
  const visible = visibleNav(features.evaluationCenter)
  return <div className="app-shell">
    <aside className="sidebar" aria-label="主导航">
      <div className="sidebar-brand" aria-label="TieredWaterfall">
        <img src="/icon.svg" alt="" width={28} height={28}/><span>TieredWaterfall</span>
      </div>
      <nav className="nav-list">
        {visible.map(({ page, to, label, icon: Icon }) => <a key={page} href={to}
          className={`nav-item${active === page ? ' active' : ''}`}
          aria-current={active === page ? 'page' : undefined}
          onClick={event => { event.preventDefault(); navigate(to) }}>
          <Icon size={17}/><span>{label}</span>
        </a>)}
      </nav>
    </aside>
    <div className="shell-main">
      <header className="topbar">
        <nav className="crumbs" aria-label="路径导航">
          {path.map((crumb, index) => <span className="crumb" key={`${crumb.label}-${index}`}>
            {index > 0 && <ChevronRight size={14} className="crumb-sep"/>}
            {crumb.to ? <a href={crumb.to} onClick={event => { event.preventDefault(); navigate(crumb.to!) }}>{crumb.label}</a>
              : <span className="crumb-current" aria-current="page">{crumb.label}</span>}
          </span>)}
        </nav>
        <div className="topbar-tools">
          {features.commandPalette && <button type="button" className="palette-trigger" onClick={() => setPalette(true)}>
            <Command size={14}/><span>命令</span><kbd>⌘K</kbd>
          </button>}
        </div>
      </header>
      <div className="shell-content">{children}</div>
    </div>
    {features.commandPalette && <CommandPalette open={palette} close={() => setPalette(false)}/>}
  </div>
}
