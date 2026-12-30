// 全站统一的日期、数字与耗时格式化，避免各文件重复构造 Intl 实例

// 列表中的创建时间：精确到分钟
export const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })
// 调用记录等需要精确到秒的场景
export const dateTimeSecond = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' })
// 计数：千分位
export const count = new Intl.NumberFormat('zh-CN')

export function formatElapsed(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000))
  if (seconds < 60) return `${seconds} 秒`
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`
}

export function formatPercent(value: number, total: number): string {
  return total ? `${Math.round((value / total) * 100)}%` : '—'
}
