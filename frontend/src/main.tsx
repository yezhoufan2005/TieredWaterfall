import { StrictMode, Suspense, lazy, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { ErrorBoundary } from './app/ErrorBoundary'
import { parseRoute, type Resolved } from './app/router'
import { Loading } from './components/ui'
import './style.css'

// 路由级懒加载：各页面单独分包，降低首屏脚本体积；命名导出转为默认导出供 lazy 使用
const HomePage = lazy(() => import('./pages/Home').then(m => ({ default: m.HomePage })))
const FieldsPage = lazy(() => import('./pages/FieldsPage').then(m => ({ default: m.FieldsPage })))
const FieldWorkbenchPage = lazy(() => import('./pages/FieldWorkbench').then(m => ({ default: m.FieldWorkbenchPage })))
const ReportsPage = lazy(() => import('./pages/ReportsList').then(m => ({ default: m.ReportsPage })))
const ReportWorkbenchPage = lazy(() => import('./pages/ReportWorkbench').then(m => ({ default: m.ReportWorkbenchPage })))
const RulesPage = lazy(() => import('./pages/RulesPage').then(m => ({ default: m.RulesPage })))
const ModelPage = lazy(() => import('./pages/ModelPage').then(m => ({ default: m.ModelPage })))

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

  return <Suspense fallback={<Loading className="page-loading" text="正在载入页面…"/>}>
    {route.page === 'home' ? <HomePage/>
      : route.page === 'fields' ? <FieldsPage/>
      : route.page === 'field' ? <FieldWorkbenchPage key={route.id} taskId={route.id}/>
      : route.page === 'reports' ? <ReportsPage/>
      : route.page === 'report' ? <ReportWorkbenchPage key={route.id} reportId={route.id}/>
      : route.page === 'rules' ? <RulesPage key={route.tab} tab={route.tab}/>
      : route.page === 'model' ? <ModelPage tab={route.tab}/>
      : <HomePage/>}
  </Suspense>
}

createRoot(document.getElementById('root')!).render(<StrictMode>
  <ConfigProvider locale={zhCN} theme={{ token: {
    colorPrimary: '#08796e', colorLink: '#08796e', borderRadius: 6, controlHeight: 32, fontSize: 13,
    fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
  } }}>
    <ErrorBoundary><App/></ErrorBoundary>
  </ConfigProvider>
</StrictMode>)
