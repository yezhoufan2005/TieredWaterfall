import { Button, Tooltip } from 'antd'
import { ArrowLeft, CheckCheck, ChevronDown, ChevronUp, FileText, History, PencilLine, ScanText, ShieldCheck } from 'lucide-react'
import { decision, originalTerm, type RecordRow } from './demo'

export function Status({ row }: { row: RecordRow }) {
  const { status } = decision(row)
  return <span className="status" data-status={status}>{status}</span>
}

type Props = {
  row: RecordRow
  position: number
  total: number
  move: (offset: number) => void
  back: () => void
  review: (edit: boolean) => void
}

export function Details({ row, position, total, move, back, review }: Props) {
  const { term, candidates, status, result } = decision(row)
  const original = originalTerm(row)
  const sediment = row.table === 'ST_SED_R' && row.code === 'S'
  const changed = row.history.length > 0 && original !== term
  const source = changed ? '人工修正' : sediment ? 'SL 323—2011 · 第 6.12 节 · 表 53' : '演示字段对照表'
  return <aside aria-label="字段详情" className="details">
    <div className="detail-bar">
      <button type="button" className="back" aria-label="返回清单" onClick={back}><ArrowLeft size={18}/></button>
      <h2>字段详情</h2><small>{position + 1} / {total}</small>
      <Tooltip title="上一条"><Button type="text" size="small" aria-label="上一条" disabled={!position} icon={<ChevronUp size={17}/>} onClick={() => move(-1)}/></Tooltip>
      <Tooltip title="下一条"><Button type="text" size="small" aria-label="下一条" disabled={position === total - 1} icon={<ChevronDown size={17}/>} onClick={() => move(1)}/></Tooltip>
    </div>
    <div className="detail-body" key={row.id}>
      <div className="field-title"><h3 className="code">{row.table}.{row.code}</h3><Status row={row}/></div>
      <dl>
        <dt>表描述</dt><dd>{row.tableNote || '未提供'}</dd>
        <dt>字段描述</dt><dd>{row.note || '未提供'}</dd>
      </dl>
      <section>
        <h4><ScanText size={17}/>业务术语<Button type="link" size="small" onClick={() => review(true)} icon={<PencilLine size={14}/>}>{term ? '修正' : '补充'}</Button></h4>
        <strong>{term || '未能确认业务术语'}</strong>
        {term ? <p className="source"><FileText size={14}/>{source}</p> : <p className="muted">当前表与字段组合在演示对照表中没有对应术语。</p>}
      </section>
      <section>
        <h4><ShieldCheck size={17}/>分类与分级</h4>
        {result ? <>
          <strong>{result.path}</strong>
          <div className="grade-row">{status === '已复核' ? '人工确认级别' : result.reference ? '最低参考级别' : '规则级别'}<b>{result.grade} 级</b></div>
          <p className="source"><FileText size={14}/>{result.source}</p>
          {result.reference && status !== '已复核' && <p className="notice">仅有标准参考值。实际级别还需结合数据规模、覆盖范围与使用场景核定。</p>}
        </> : candidates.length ? <>
          <p className="notice">同一术语有多条规则，需核对所属业务。</p>
          {candidates.map(c => <p key={c.path}>{c.path} · {c.grade} 级</p>)}
          <p className="source">{candidates[0].source}</p>
        </> : <p className="muted">{term ? '演示规则未覆盖该术语，需补充判定依据。' : '术语未确认，已跳过分类分级。'}</p>}
      </section>
      {row.history.length > 0 && <section>
        <h4><History size={16}/>复核记录</h4>
        <p>初始术语：{original || '未确认'}</p>
        {row.history.map((item, i) => <div key={i} className="entry">
          <strong>{item.term}{item.choice ? ` · ${item.choice.path} · ${item.choice.grade} 级` : ' · 重新判定'}</strong>
          <p>{item.reason}</p>
        </div>)}
      </section>}
    </div>
    <div className="detail-footer">
      <Button block type="primary" icon={candidates.length ? <CheckCheck size={17}/> : <PencilLine size={16}/>}
        onClick={() => review(!candidates.length)}>
        {candidates.length ? status === '已复核' ? '重新复核' : '人工复核' : term ? '修正业务术语' : '补充业务术语'}
      </Button>
    </div>
  </aside>
}
