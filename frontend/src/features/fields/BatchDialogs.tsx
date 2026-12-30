import { useMemo, useState } from 'react'
import { Input, Modal } from 'antd'
import type { RecordRow } from '../../lib/api'
import { dialogGuard, DialogActions } from '../../components/dialog'
import { HelpTip, Required } from '../../components/ui'

type Closable = { close: () => void }

// 仅候选唯一、非同名、非标准参考且未复核的行可批量复核，其余在对话框和服务端逐行说明原因
function eligible(row: RecordRow) {
  return row.status !== '已复核' && !!row.term && !row.relatedTerm
    && row.candidates.length === 1 && !row.candidates[0].reference
}

function reasonOf(row: RecordRow) {
  if (row.status === '已复核') return '已复核'
  if (!row.term) return '术语未确认'
  if (row.relatedTerm) return '存在同名候选需逐条核对'
  if (row.candidates.length > 1) return '存在多条规则需逐条核对'
  if (!row.candidates.length) return '无匹配候选'
  if (row.candidates[0].reference) return '仅标准参考需逐条核对'
  return ''
}

export function BatchReviewDialog({ rows, busy, close, apply }: Closable & {
  rows: RecordRow[]
  busy: boolean
  apply: (path: string, grade: number, reason: string) => void
}) {
  const options = useMemo(() => {
    const counts = new Map<string, { path: string; grade: number; count: number }>()
    for (const row of rows) {
      if (!eligible(row)) continue
      const { path, grade } = row.candidates[0]
      const key = `${path}|${grade}`
      counts.set(key, { path, grade, count: (counts.get(key)?.count ?? 0) + 1 })
    }
    return [...counts.values()].sort((a, b) => b.count - a.count)
  }, [rows])
  const [picked, setPicked] = useState('')
  const [reason, setReason] = useState('')
  const selected = options.find(option => `${option.path}|${option.grade}` === picked)
  const skipped = rows.filter(row => {
    const why = reasonOf(row)
    return why || (selected && (row.candidates[0].path !== selected.path || row.candidates[0].grade !== selected.grade))
  })
  const applicable = selected?.count ?? 0
  const valid = !!selected && !!reason.trim()

  const dirty = !!picked || !!reason
  return <Modal centered open title="批量复核" width={620} okText={selected ? `确认复核 ${applicable} 条` : '确认复核'}
    onCancel={close} confirmLoading={busy} okButtonProps={{ disabled: !valid }}
    {...dialogGuard(dirty)}
    footer={(_, { OkBtn }) => <DialogActions reset={dirty ? () => { setPicked(''); setReason('') } : undefined}><OkBtn/></DialogActions>}
    onOk={() => selected && apply(selected.path, selected.grade, reason.trim())}>
    <p className="muted">已选 {rows.length} 个字段。仅对选定同一分类路径与级别、候选唯一且不是仅标准参考的行生效，逐行记录复核依据；冲突或需判断的行自动跳过</p>
    {!options.length
      ? <p className="notice">所选字段中没有可直接批量复核的行，请逐条核对</p>
      : <div className="preview batch-options" role="radiogroup" aria-label="选择分类路径与级别">
        {options.map(option => {
          const key = `${option.path}|${option.grade}`
          return <label key={key} className="choice">
            <input type="radio" name="batch-choice" checked={picked === key} onChange={() => setPicked(key)}/>
            <span>{option.path} · {option.grade} 级<br/><small>{option.count} 个字段</small></span>
          </label>
        })}
      </div>}
    {options.length > 0 && (
      <div className="batch-preview">
        {selected && <p>将复核 <b>{applicable}</b> 条{skipped.length ? `，跳过 ${skipped.length} 条` : ''}</p>}
        {skipped.length > 0 && <ul className="skip-list">
          {skipped.slice(0, 8).map(row => <li key={row.id}>
            <span className="code">{row.table}.{row.code}</span>：{reasonOf(row) || '候选与所选分类不一致'}
          </li>)}
          {skipped.length > 8 && <li>另有 {skipped.length - 8} 条跳过</li>}
        </ul>}
      </div>
    )}
    <label htmlFor="batch-review-reason"><span className="label-text">统一复核依据<Required/><HelpTip label="统一复核依据" text="说明批量复核所依据的标准条目或业务用途，每一行都会记录该依据"/></span></label>
    <Input.TextArea id="batch-review-reason" rows={2} maxLength={500} value={reason}
      onChange={e => setReason(e.target.value)} placeholder="例如：已逐条核对标准字段定义与业务用途"/>
  </Modal>
}

export function BatchAdoptDialog({ rows, ready, busy, close, apply }: Closable & {
  rows: RecordRow[]
  ready: number[] // 审查通过且有效的建议对应的行
  busy: boolean
  apply: (rows: number[], reason: string) => void
}) {
  const [reason, setReason] = useState('')
  const readySet = new Set(ready)
  const selectedReady = rows.filter(row => readySet.has(row.id))
  const skipped = rows.length - selectedReady.length
  const valid = reason.trim() && selectedReady.length > 0
  return <Modal centered open title="批量采纳模型建议" okText={`采纳 ${selectedReady.length} 条`}
    onCancel={close} confirmLoading={busy} okButtonProps={{ disabled: !valid }}
    {...dialogGuard(!!reason)}
    footer={(_, { OkBtn }) => <DialogActions reset={reason ? () => setReason('') : undefined}><OkBtn/></DialogActions>}
    onOk={() => apply(selectedReady.map(row => row.id), reason.trim())}>
    <p>已选 {rows.length} 个字段，其中审查通过且仍有效的建议 {selectedReady.length} 条{skipped ? `，${skipped} 条跳过` : ''}</p>
    {skipped > 0 && <p className="muted">未通过审查、未生成或已失效的建议不会采纳</p>}
    {selectedReady.length > 0 && <p className="muted">分类分级建议采纳后为已复核，术语建议采纳后按新术语重新判定；每行记录模型和提示版本</p>}
    <label htmlFor="batch-adopt-reason"><span className="label-text">统一复核依据<Required/><HelpTip label="统一复核依据" text="说明批量采纳模型建议的依据，如已抽查模型理由与标准定义一致"/></span></label>
    <Input.TextArea id="batch-adopt-reason" rows={2} maxLength={500} value={reason}
      onChange={e => setReason(e.target.value)} placeholder="例如：已逐条抽查模型理由与标准定义一致"/>
  </Modal>
}
