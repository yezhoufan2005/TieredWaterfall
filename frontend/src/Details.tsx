import type { ReactNode } from 'react'
import { Button, Tooltip } from 'antd'
import { ArrowLeft, BookPlus, ChevronDown, ChevronUp, FileText, History, PencilLine, ScanText, ShieldCheck, UserCheck } from 'lucide-react'
import type { RecordRow, Task } from './api'

export function Status({ row }: { row: RecordRow }) {
  const { status } = row
  return <span className="status" data-status={status}>{status}</span>
}

type Props = {
  row: RecordRow
  standard?: NonNullable<Task['catalog']['fields']>[string]
  position: number
  total: number
  move: (offset: number) => void
  back: () => void
  review: (edit: boolean) => void
  // 把人工复核结论批准为项目规则，仅已复核且选定分类分级的行可用
  approve?: () => void
  // 模型建议区，放在规则结论之后、复核记录之前
  model?: ReactNode
}

export function Details({ row, standard, position, total, move, back, review, approve, model }: Props) {
  const { term, candidates, status, result, original, termSource: source } = row
  const project = result?.source.startsWith('项目扩展规则') && status !== '已复核'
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
        <p className="source"><FileText size={14}/>{source}</p>
        {standard && <details className="evidence">
          <summary>标准原表 · {standard.dataType}{standard.unit && ` · ${standard.unit}`}</summary>
          <p>{standard.purpose}</p><p>{standard.name}：{standard.description || '未定位到同名定义'}</p>
          {!source.includes(standard.source) && <p className="muted">{standard.source}</p>}
          {standard.caution && !source.includes(standard.caution) && <p className="notice">{standard.caution}</p>}
        </details>}
      </section>
      <section>
        <h4><ShieldCheck size={17}/>分类分级</h4>
        {result ? <>
          <strong>{result.path}</strong>
          <div className="grade-row">{status === '已复核' ? '人工确认级别' : result.reference ? '最低参考级别' : result.source.startsWith('业务倾向') ? '业务倾向级别' : project ? '项目规则级别' : '规则级别'}<b>{result.grade} 级</b></div>
          <p className="source"><FileText size={14}/>{result.source}</p>
          {result.reference && status !== '已复核' && <p className="notice">仅有标准参考值。实际级别还需结合数据规模、覆盖范围与使用场景核定</p>}
          {result.source.startsWith('业务倾向') && status !== '已复核' && <p className="notice">按人工结果归纳的业务倾向匹配，带主观性，与标准不冲突但不是标准结论</p>}
          {project && <p className="notice">按本项目人工批准的扩展规则匹配，规则库原有候选 {Math.max(0, candidates.length - 1)} 条，可在人工复核中改选</p>}
          {status === '已复核' && approve && row.history.at(-1)?.choice && <Button className="adopt" icon={<BookPlus size={15}/>} onClick={approve}>批准为项目规则</Button>}
        </> : candidates.length ? <>
          <p className="notice">{row.relatedTerm ? `仅字段名「${row.relatedTerm}」相同，需核对业务对象和用途` : '同一术语有多条规则，需核对所属业务'}</p>
          {candidates.map(c => <div key={`${c.path}:${c.grade}`} className="entry">
            <strong>{c.path} · {c.grade} 级</strong>
            <p>{c.source}</p>
          </div>)}
        </> : <p className="muted">{term ? '当前目录未覆盖该术语，需补充判定依据' : '术语未确认，已跳过分类分级'}</p>}
      </section>
      {model}
      {row.history.length > 0 && <section>
        <h4><History size={16}/>复核记录</h4>
        <p>初始术语：{original || '未确认'}</p>
        {row.history.map((item, i) => <div key={i} className="entry">
          <strong>{item.term}{item.choice ? ` · ${item.choice.path} · ${item.choice.grade} 级` : ' · 重新判定'}</strong>
          <p>{item.reason}</p>
          {item.adopted && <small>采纳模型建议 · {item.adopted}</small>}
        </div>)}
      </section>}
    </div>
    <div className="detail-footer">
      <Button block type="primary" icon={candidates.length ? <UserCheck size={17}/> : <PencilLine size={16}/>}
        onClick={() => review(!candidates.length)}>
        {candidates.length ? status === '已复核' ? '重新复核' : '人工复核' : term ? '修正业务术语' : '补充业务术语'}
      </Button>
    </div>
  </aside>
}
