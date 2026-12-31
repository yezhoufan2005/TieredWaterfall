import { useEffect, useRef } from 'react'

export const REFRESH_EVENT = 'tw:refresh'

// 顶栏全局刷新：各页监听事件重新拉取当前数据，保留页内筛选与选中态
export function useRefresh(handler: () => void) {
  const latest = useRef(handler)
  useEffect(() => { latest.current = handler })
  useEffect(() => {
    const listener = () => latest.current()
    window.addEventListener(REFRESH_EVENT, listener)
    return () => window.removeEventListener(REFRESH_EVENT, listener)
  }, [])
}
