import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Button } from 'antd'
import { AlertTriangle } from 'lucide-react'

type Props = { children: ReactNode }
type State = { error: Error | null }

// 顶层错误边界：页面渲染异常时保留外壳可用，展示错误信息并允许重载，避免整页白屏
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('页面渲染异常', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return <div className="error-boundary" role="alert">
      <AlertTriangle size={28} aria-hidden="true"/>
      <h2>页面出现意外错误</h2>
      <p>当前页面渲染失败，已保存的数据不受影响。可以重新载入页面继续操作。</p>
      <code>{this.state.error.message}</code>
      <div className="actions">
        <Button type="primary" onClick={() => { location.href = location.pathname + location.search }}>重新载入</Button>
        <Button onClick={() => { location.href = '/' }}>返回首页</Button>
      </div>
    </div>
  }
}
