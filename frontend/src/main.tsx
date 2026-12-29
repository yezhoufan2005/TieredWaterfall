import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { parseRoute, type Resolved } from './app/router'
import { DemoPage } from './pages/DemoPage'
import { FieldWorkbenchPage } from './pages/FieldWorkbench'
import { FieldsPage } from './pages/FieldsList'
import { HistoryPage } from './pages/HistoryPage'
import { HomePage } from './pages/Home'
import { ModelPage } from './pages/ModelPage'
import { RulesPage } from './pages/RulesPage'
import { Reports } from './Reports'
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
  if (route.page === 'reports') return <Reports/>
  if (route.page === 'report') return <Reports key={route.id} reportId={route.id}/>
  if (route.page === 'rules') return <RulesPage/>
  if (route.page === 'model') return <ModelPage/>
  if (route.page === 'history') return <HistoryPage/>
  return <DemoPage/>
}

createRoot(document.getElementById('root')!).render(<StrictMode>
  <ConfigProvider locale={zhCN} theme={{ token: {
    colorPrimary: '#08796e', colorLink: '#08796e', borderRadius: 6, controlHeight: 35,
    fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
  } }}>
    <App/>
  </ConfigProvider>
</StrictMode>)
