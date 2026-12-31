// 轻量路径路由：不引入额外依赖，统一旧查询参数链接到新路径，便于刷新和书签恢复

export type Route =
  | { page: 'home' }
  | { page: 'fields' }
  | { page: 'field'; id: number }
  | { page: 'reports' }
  | { page: 'report'; id: number }
  | { page: 'rules'; tab?: string }
  | { page: 'model'; tab?: string }

export type Resolved = { route: Route; redirect?: string }

const fieldQueryKeys = ['status', 'reason', 'q', 'page', 'row', 'guide'] as const

function positive(value: string | null): number | undefined {
  const number = Number(value)
  return Number.isInteger(number) && number > 0 ? number : undefined
}

export function parseRoute(pathname: string, search: string): Resolved {
  const params = new URLSearchParams(search)
  const path = pathname.replace(/\/+$/, '') || '/'
  const parts = path.split('/').filter(Boolean).map(part => {
    try { return decodeURIComponent(part) } catch { return part }
  })

  if (path === '/') {
    // 旧链接：?view=reports&task=编号&report=编号
    if (params.get('view') === 'reports') {
      const report = positive(params.get('report'))
      const task = positive(params.get('task'))
      if (report) {
        const query = task ? `?task=${task}` : ''
        return { route: { page: 'report', id: report }, redirect: `/reports/${report}${query}` }
      }
      return { route: { page: 'reports' }, redirect: `/reports${task ? `?task=${task}` : ''}` }
    }
    // 旧链接：?task=编号（字段工作台），保留筛选、选中行和演示步骤
    const task = positive(params.get('task'))
    if (task) {
      const next = new URLSearchParams()
      for (const key of fieldQueryKeys) {
        const value = params.get(key)
        if (value !== null && value !== '') next.set(key, value)
      }
      const query = next.toString()
      return { route: { page: 'field', id: task }, redirect: `/fields/${task}${query ? `?${query}` : ''}` }
    }
    return { route: { page: 'home' } }
  }

  if (parts[0] === 'history') return { route: { page: 'fields' }, redirect: '/fields' }

  if (parts[0] === 'fields') {
    if (parts.length === 1) return { route: { page: 'fields' } }
    const id = positive(parts[1])
    if (id) return { route: { page: 'field', id }, ...(parts.length > 2 ? { redirect: `/fields/${id}` } : {}) }
    return { route: { page: 'fields' }, redirect: '/fields' }
  }
  if (parts[0] === 'reports') {
    if (parts.length === 1) return { route: { page: 'reports' } }
    const id = positive(parts[1])
    if (id) return { route: { page: 'report', id }, ...(parts.length > 2 ? { redirect: `/reports/${id}` } : {}) }
    return { route: { page: 'reports' }, redirect: '/reports' }
  }
  if (parts[0] === 'rules') {
    const tab = parts[1]
    if (!tab) return { route: { page: 'rules', tab: 'catalog' }, redirect: '/rules/catalog' }
    if (['catalog', 'report-rules', 'diff'].includes(tab)) return { route: { page: 'rules', tab } }
    return { route: { page: 'rules', tab: 'catalog' }, redirect: '/rules/catalog' }
  }
  if (parts[0] === 'model') {
    const tab = parts[1]
    if (!tab) return { route: { page: 'model', tab: 'service' }, redirect: '/model/service' }
    if (['service', 'evaluation'].includes(tab)) return { route: { page: 'model', tab } }
    return { route: { page: 'model', tab: 'service' }, redirect: '/model/service' }
  }
  if (parts.length === 1 && parts[0] === 'demo') return { route: { page: 'home' }, redirect: '/' }
  return { route: { page: 'home' }, redirect: '/' }
}

export function navigate(to: string, replace = false) {
  if (replace) history.replaceState(null, '', to)
  else history.pushState(null, '', to)
  window.dispatchEvent(new PopStateEvent('popstate'))
}
