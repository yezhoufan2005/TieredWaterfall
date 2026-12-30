import { useEffect, useState } from 'react'
import { Button, Input, Select } from 'antd'
import { Plus, Trash2 } from 'lucide-react'
import type { ReportMetadata } from '../api'
import { HelpTip, Required } from '../ui'

export type ContextItem = NonNullable<ReportMetadata['context']>[number]
export type Association = NonNullable<ReportMetadata['associations']>[number]
export type SceneKey = 'coverage' | 'precision' | 'scale' | 'depth' | 'importance'
export type ReportDialog = 'create' | 'context' | 'review' | 'assist' | 'export'

export const contextKinds: ContextItem['kind'][] = [
  '关联部门', '精度', '规模', '深度', '覆盖度', '重要性', '事件场景', '脱敏', '其他',
]
export const associationKinds: Association['kind'][] = ['同表关联', '跨表关联', '对象-位置', '对象-精度', '对象-时间', '其他']
export const sceneKeys: [SceneKey, string][] = [
  ['coverage', '覆盖度'], ['precision', '精度'], ['scale', '规模'], ['depth', '深度'], ['importance', '重要性'],
]
export const ruleFactors = ['关联部门', '精度', '规模', '深度', '覆盖度', '重要性', '事件场景', '脱敏', '字段关联', '其他'] as const
export const ruleEffects = ['提级', '转复核', '说明'] as const

export const emptyMeta = (): ReportMetadata => ({
  title: '', reportType: '', issuer: '', issuedAt: '', region: '', period: '', purpose: '',
  sharingScope: '内部使用', releaseForm: '原始明细', description: '', context: [],
  sceneProfile: {
    coverage: {value: '', source: ''}, precision: {value: '', source: ''}, scale: {value: '', source: ''},
    depth: {value: '', source: ''}, importance: {value: '', source: ''},
  },
  associations: [],
})

export const count = new Intl.NumberFormat('zh-CN')
export const stamp = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' })

// 运行中任务按秒刷新已用时间，状态只在定时回调中更新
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

export function MetadataForm({ value, onChange, basic, hideTitle }: {
  value: ReportMetadata
  onChange: (next: ReportMetadata) => void
  basic?: boolean
  hideTitle?: boolean
}) {
  const set = <K extends keyof ReportMetadata>(key: K, next: ReportMetadata[K]) =>
    onChange({ ...value, [key]: next })
  const context = value.context ?? []
  function setContext(index: number, next: ContextItem) {
    set('context', context.map((item, i) => i === index ? next : item))
  }
  const scene = value.sceneProfile ?? {}
  function setScene(key: SceneKey, next: {value?: string; source?: string}) {
    set('sceneProfile', {...scene, [key]: {...(scene[key] ?? {value: '', source: ''}), ...next}})
  }
  const associations = value.associations ?? []
  function setAssociation(index: number, next: Association) {
    set('associations', associations.map((item, i) => i === index ? next : item))
  }
  return <div className="report-form">
    {!hideTitle && <label><span className="label-text">报告标题<Required/></span><Input value={value.title} onChange={e => set('title', e.target.value)} maxLength={256}/></label>}
    <div className="report-form-grid">
      <label>报告类型<Input value={value.reportType} onChange={e => set('reportType', e.target.value)} placeholder="年度水资源公报 / 汛情简报"/></label>
      <label>编制单位<Input value={value.issuer} onChange={e => set('issuer', e.target.value)}/></label>
      <label>发布日期<Input value={value.issuedAt} onChange={e => set('issuedAt', e.target.value)} placeholder="2024-03"/></label>
      <label>区域<Input value={value.region} onChange={e => set('region', e.target.value)} placeholder="流域或行政区"/></label>
      <label>时间范围<Input value={value.period} onChange={e => set('period', e.target.value)} placeholder="2024年"/></label>
      <label>用途<Input value={value.purpose} onChange={e => set('purpose', e.target.value)}/></label>
      <label><span className="label-text">共享范围<HelpTip label="共享范围" text="报告数据的共享对象；公开服务可能与较高基线冲突，触发转人工复核"/></span>
        <Select value={value.sharingScope} onChange={next => set('sharingScope', next)}
          options={['内部使用', '跨部门共享', '公开服务', '其他'].map(name => ({ value: name, label: name }))}/></label>
      <label><span className="label-text">发布形式<HelpTip label="发布形式" text="报告对外呈现的形式；脱敏结果可能触发降级候选，需人工确认，不自动降级"/></span>
        <Select value={value.releaseForm} onChange={next => set('releaseForm', next)}
          options={['原始明细', '汇总统计', '脱敏结果', '其他'].map(name => ({ value: name, label: name }))}/></label>
    </div>
    <label>报告说明<Input.TextArea rows={2} value={value.description} onChange={e => set('description', e.target.value)} maxLength={2000}/></label>
    {!basic && <>
    <div className="context-head"><strong>场景画像</strong><span className="muted">定级要素由人工或解析结果填写，保留来源</span></div>
    {sceneKeys.map(([key, label]) => <div className="context-row scene-row" key={key}>
      <span className="context-kind">{label}</span>
      <Input value={scene[key]?.value ?? ''} onChange={e => setScene(key, {value: e.target.value})}
        placeholder={`${label}取值，例如：高精度 / 全流域 / 大规模`}/>
      <Input value={scene[key]?.source ?? ''} onChange={e => setScene(key, {source: e.target.value})}
        placeholder="来源，例如：报告说明第 3 节"/>
    </div>)}
    <div className="context-head">
      <strong>上下文项</strong>
      <Button size="small" icon={<Plus size={14}/>} onClick={() => set('context', [...context, {kind: '关联部门', value: '', source: ''}])}>添加</Button>
    </div>
    {context.length === 0 && <p className="muted">未填写上下文项。报告级结论按字段最高级别和发布形式推导</p>}
    {context.map((item, index) => <div className="context-row" key={index}>
      <Select value={item.kind} onChange={next => setContext(index, {...item, kind: next})}
        options={contextKinds.map(kind => ({ value: kind, label: kind }))}/>
      <Input value={item.value} onChange={e => setContext(index, {...item, value: e.target.value})}
        placeholder="例如：多个业务部门 / 高精度 / 已脱敏"/>
      <Input value={item.source} onChange={e => setContext(index, {...item, source: e.target.value})}
        placeholder="来源，例如：报告说明第 2 节"/>
      <Button type="text" aria-label="删除上下文项" icon={<Trash2 size={15}/>}
        onClick={() => set('context', context.filter((_, i) => i !== index))}/>
    </div>)}
    <div className="context-head">
      <strong>字段关联</strong>
      <Button size="small" icon={<Plus size={14}/>} onClick={() => set('associations', [...associations, {kind: '跨表关联', rowIds: [], description: '', source: ''}])}>添加</Button>
    </div>
    {associations.length === 0 && <p className="muted">未填写字段关联。跨表、对象-位置、对象-精度、对象-时间关联可触发组合放大校验</p>}
    {associations.map((item, index) => <div className="context-row association-row" key={index}>
      <Select value={item.kind} onChange={next => setAssociation(index, {...item, kind: next})}
        options={associationKinds.map(kind => ({ value: kind, label: kind }))}/>
      <RowIdsInput value={item.rowIds} onChange={rowIds => setAssociation(index, {...item, rowIds})}/>
      <Input value={item.description} onChange={e => setAssociation(index, {...item, description: e.target.value})}
        placeholder="关联说明"/>
      <Input value={item.source} onChange={e => setAssociation(index, {...item, source: e.target.value})}
        placeholder="来源，例如：表 1-2 说明"/>
      <Button type="text" aria-label="删除字段关联" icon={<Trash2 size={15}/>}
        onClick={() => set('associations', associations.filter((_, i) => i !== index))}/>
    </div>)}
    </>
    }
  </div>
}

// 字段来源序号输入保留原始文本，避免输入分隔符时被即时解析吞掉
export function RowIdsInput({ value, onChange }: { value: number[]; onChange: (next: number[]) => void }) {
  const joined = value.join(',')
  const [draft, setDraft] = useState({ joined, text: joined })
  // 外部重置时以传入值为准
  const text = draft.joined === joined ? draft.text : joined
  return <Input value={text} onChange={e => {
    const ids = parseIds(e.target.value)
    setDraft({ joined: ids.join(','), text: e.target.value })
    onChange(ids)
  }} placeholder="字段来源序号"/>
}

function parseIds(text: string): number[] {
  return text.split(/[,，\s]+/).map(Number).filter(n => Number.isInteger(n) && n > 0)
}

// 长任务耗时按秒展示，超过一分钟显示分秒
export function formatElapsed(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  if (seconds < 60) return `${seconds} 秒`
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`
}
