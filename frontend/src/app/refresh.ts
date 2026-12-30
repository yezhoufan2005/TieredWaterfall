import { useEffect } from 'react'

export const REFRESH_EVENT = 'tw:refresh'

// 顶栏全局刷新：各页监听事件重新拉取当前数据，保留页内筛选与选中态
export function requestRefresh() {
  window.dispatchEvent(new Event(REFRESH_EVENT))
}

export function useRefresh(handler: () => void) {
  useEffect(() => {
    const listener = () => handler()
    window.addEventListener(REFRESH_EVENT, listener)
    return () => window.removeEventListener(REFRESH_EVENT, listener)
  })
}
