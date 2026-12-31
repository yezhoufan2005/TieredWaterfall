import { useEffect, useState, type ComponentProps, type ReactNode } from 'react'
import { Button, Input, Pagination, Tooltip } from 'antd'
import { ChevronLeft, ChevronRight, CircleHelp, RotateCcw, Search, X } from 'lucide-react'
import { formatElapsed } from '../lib/format'

type SearchProps = {
  value: string
  onChange: (value: string) => void
  placeholder: string
  label: string
  className?: string
  autoFocus?: boolean
  onKeyDown?: ComponentProps<typeof Input>['onKeyDown']
}

// 全局搜索框：统一宽度、图标和占位文案风格，不再写“搜索”前缀和布尔检索提示
export function SearchInput({ value, onChange, placeholder, label, className, autoFocus, onKeyDown }: SearchProps) {
  return <Input className={`search-input${className ? ` ${className}` : ''}`} prefix={<Search size={15}/>} allowClear
    value={value} autoFocus={autoFocus} onKeyDown={onKeyDown}
    onChange={event => onChange(event.target.value)} placeholder={placeholder} aria-label={label}/>
}

// 必填标记：表单必填项统一用红色星号标注
export function Required() {
  return <span className="required" aria-label="必填">*</span>
}

// 问号帮助：难理解的字段或选项悬停时显示解释文字
export function HelpTip({ text, label }: { text: string; label?: string }) {
  return <Tooltip title={text} trigger={['hover', 'focus']}>
    <span className="help-tip" tabIndex={0} role="img" aria-label={`${label ? `${label}说明：` : '说明：'}${text}`}><CircleHelp size={14}/></span>
  </Tooltip>
}

// 表单字段标签：统一“文字 + 必填星号 + 问号帮助”的排布，包裹输入或配合 htmlFor 使用
export function FieldLabel({ label, required, help, htmlFor, children }: {
  label: string
  required?: boolean
  help?: string
  htmlFor?: string
  children?: ReactNode
}) {
  return <label htmlFor={htmlFor}>
    <span className="label-text">{label}{required && <Required/>}{help && <HelpTip text={help} label={label}/>}</span>
    {children}
  </label>
}

// 统一加载态：旋转指示 + 文案，页面、弹窗和列表共用
export function Loading({ text = '正在载入…', className }: { text?: string; className?: string }) {
  return <div className={`loading-state${className ? ` ${className}` : ''}`} role="status" aria-live="polite">
    <span className="loading-spinner" aria-hidden="true"/><span>{text}</span>
  </div>
}

// 统一列表空态：图标 + 提示文字 + 可选操作按钮，各列表与工作台共用
export function EmptyState({ icon, title, action }: { icon: ReactNode; title: string; action?: ReactNode }) {
  return <div className="empty-state">
    {icon}
    <p>{title}</p>
    {action}
  </div>
}

// 演示引导条：字段级和报告级引导共用，只负责步骤、进度与翻页按钮
export function GuideShell({ step, total, title, action, label = '演示引导', go, reset, exit, children }: {
  step: number
  total: number
  title: string
  action?: ReactNode
  label?: string
  go: (delta: number) => void
  reset: () => void
  exit: () => void
  children: ReactNode
}) {
  return <section className="guide" aria-label={label} aria-live="polite">
    <div className="guide-head">
      <span className="guide-badge">演示引导 · 合成样例</span>
      <small>{step + 1} / {total}</small>
      <h2>{title}</h2>
      <div className="guide-actions">
        {action}
        <Button size="small" icon={<ChevronLeft size={15}/>} disabled={!step} onClick={() => go(-1)}>上一步</Button>
        {step < total - 1
          ? <Button size="small" type="primary" icon={<ChevronRight size={15}/>} iconPosition="end" onClick={() => go(1)}>下一步</Button>
          : <Button size="small" type="primary" onClick={exit}>完成</Button>}
        <Button type="text" size="small" icon={<RotateCcw size={14}/>} onClick={reset}>重置样例</Button>
        <Button type="text" size="small" aria-label="结束演示" icon={<X size={15}/>} onClick={exit}/>
      </div>
    </div>
    {children}
  </section>
}

// 运行中任务按秒刷新已用时间，状态只在定时回调中更新，避免父组件每秒重渲染
export function Elapsed({ start, active }: { start?: string | null; active: boolean }) {
  const [state, setState] = useState<{ start?: string; ms: number }>({ ms: 0 })
  useEffect(() => {
    if (!active || !start) return
    const started = new Date(start).getTime()
    const timer = setInterval(() => setState({ start, ms: Date.now() - started }), 1000)
    return () => clearInterval(timer)
  }, [start, active])
  const ms = active && start && state.start === start ? state.ms : 0
  return <>{formatElapsed(ms)}</>
}

// 状态标签：字段、报告与解析任务共用同一套文字与颜色语义
export function StatusTag({ status, label }: { status: string; label?: string }) {
  return <span className="status" data-status={status}>{label ?? status}</span>
}

// 列表分页脚注：字段任务与报告任务列表共用条数提示与分页器
export function ListFooter({ total, current, pageSize, changePage }: {
  total: number
  current: number
  pageSize: number
  changePage: (next: number, size: number) => void
}) {
  return <div className="catalog-tools list-footer">
    <small>共 {total} 条</small>
    <Pagination showSizeChanger pageSizeOptions={[10, 20, 50]} pageSize={pageSize} current={current}
      total={total} onChange={changePage}/>
  </div>
}
