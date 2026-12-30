import type { ReactNode } from 'react'
import { Button } from 'antd'
import type { ModalProps } from 'antd'

// 弹窗内有未保存改动时只允许点右上角关闭，点击遮罩或按 Esc 不关闭
export function dialogGuard(dirty: boolean): Pick<ModalProps, 'mask' | 'keyboard'> {
  return { mask: { closable: !dirty }, keyboard: !dirty }
}

// 弹窗底部只保留主操作，可选重置；关闭统一用右上角叉号
export function DialogActions({ reset, children }: { reset?: () => void; children: ReactNode }) {
  return <div className="dialog-actions">
    {reset && <Button onClick={reset}>重置</Button>}
    {children}
  </div>
}

