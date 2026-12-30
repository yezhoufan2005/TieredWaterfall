import { Bot, BookOpen, FileText, LayoutDashboard, Table2 } from 'lucide-react'

// 主导航与命令面板共用的页面清单；新增页面只改这里
export const NAV_ITEMS = [
  { page: 'home', to: '/', label: '工作台', icon: LayoutDashboard },
  { page: 'fields', to: '/fields', label: '字段任务', icon: Table2 },
  { page: 'reports', to: '/reports', label: '报告任务', icon: FileText },
  { page: 'rules', to: '/rules/catalog', label: '标准与规则', icon: BookOpen },
  { page: 'model', to: '/model/service', label: '模型与评估', icon: Bot },
] as const

export type NavItem = (typeof NAV_ITEMS)[number]

// 关闭“模型与评估”开关时隐藏对应入口，已有数据仍可通过直接链接访问
export function visibleNav(evaluationCenter: boolean): NavItem[] {
  return NAV_ITEMS.filter(item => item.page !== 'model' || evaluationCenter)
}
