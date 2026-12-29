import { useEffect, useState } from 'react'

// 投屏演示模式：放大引导文案并尝试进入全屏，偏好只存本机浏览器
export function usePresentation() {
  const [on, setOn] = useState(() => {
    try { return localStorage.getItem('tw.presenting') === '1' } catch { return false }
  })
  useEffect(() => {
    document.body.classList.toggle('presenting', on)
    try { localStorage.setItem('tw.presenting', on ? '1' : '0') } catch { /* 浏览器禁用存储时忽略 */ }
    return () => { document.body.classList.remove('presenting') }
  }, [on])
  function toggle() {
    if (on) {
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => {})
      setOn(false)
    } else {
      document.documentElement.requestFullscreen?.().catch(() => {})
      setOn(true)
    }
  }
  return { on, toggle }
}
