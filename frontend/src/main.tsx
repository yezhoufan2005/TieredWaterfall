import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { parseRoute, type Resolved } from './app/router'
import { FieldWorkbenchPage } from './pages/FieldWorkbench'
import { FieldsPage } from './pages/FieldsPage'
import { HomePage } from './pages/Home'
import { ModelPage } from './pages/ModelPage'
import { RulesPage } from './pages/RulesPage'
import { ReportWorkbenchPage } from './pages/ReportWorkbench'
import { ReportsPage } from './pages/ReportsList'
import './style.css'

// 旧查询参数链接在进入时解析并重定向到稳定路径，避免破坏书签和演示链接
function current(): Resolved {
  const result = parseRoute(location.pathname, location.search)
  if (result.redirect) history.replaceState(null, '', result.redirect)
  return result
}

function App() {
  const [route, setRoute] = useState(() => current().route)
  useEffect(() => {
    function onPop() { setRoute(current().route) }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  if (route.page === 'home') return <HomePage/>
  if (route.page === 'fields') return <FieldsPage/>
  if (route.page === 'field') return <FieldWorkbenchPage key={route.id} taskId={route.id}/>
  if (route.page === 'reports') return <ReportsPage/>
  if (route.page === 'report') return <ReportWorkbenchPage key={route.id} reportId={route.id}/>
  if (route.page === 'rules') return <RulesPage key={route.tab} tab={route.tab}/>
  if (route.page === 'model') return <ModelPage tab={route.tab}/>
  return <HomePage/>
}

createRoot(document.getElementById('root')!).render(<StrictMode>
  <ConfigProvider locale={zhCN} theme={{ token: {
    colorPrimary: '#08796e', colorLink: '#08796e', borderRadius: 6, controlHeight: 32, fontSize: 13,
    fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
  } }}>
    <App/>
  </ConfigProvider>
</StrictMode>)
