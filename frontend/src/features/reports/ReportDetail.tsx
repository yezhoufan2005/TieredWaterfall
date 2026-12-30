import { useRef } from 'react'
import { Button } from 'antd'
import { ClipboardList, FileCheck2, FileText, GitCompare, History, ListChecks, ScrollText, ShieldCheck, SlidersHorizontal, Upload, UserCheck } from 'lucide-react'
import { navigate } from '../../app/router'
import type { Report, RuleDiffState } from '../../lib/api'
import { EmptyState } from '../../components/ui'
import { dateTimeSecond as stamp } from '../../lib/format'
import { Elapsed, StatusTag } from '../../components/ui'
import { sceneKeys } from './shared'

// 报告详情面板（左栏）：结论、调整依据、证据链、上下文、规则版本差异、模板检查与复核记录
export function ReportDetail({ report, ruleDiff, context }: {
  report: Report
  ruleDiff?: RuleDiffState
  context: () => void
}) {
  const conclusion = report.conclusion
  return <aside aria-label="报告详情" className="report-detail">
    <div className="detail-bar"><h2>报告详情</h2><small>#{report.id} · v{report.version}</small>
      <Button size="small" icon={<SlidersHorizontal size={14}/>} onClick={context}>调整上下文</Button></div>
    <div className="detail-body">
      <div className="field-title"><h3>{report.metadata.title}</h3>
        <StatusTag status={conclusion.status}/></div>
      <dl>
        <dt>报告类型</dt><dd>{report.metadata.reportType || '未填写'}</dd>
        <dt>类型模板</dt><dd>{report.template ? `${report.template.name} · ${report.template.version}` : '未指定'}</dd>
        <dt>编制单位</dt><dd>{report.metadata.issuer || '未填写'}</dd>
        <dt>区域/时间</dt><dd>{report.metadata.region || '–'} · {report.metadata.period || '–'}</dd>
        <dt>共享/发布</dt><dd>{report.metadata.sharingScope} · {report.metadata.releaseForm}</dd>
        <dt>关联任务</dt><dd><a href={`/fields/${report.taskId}`} onClick={event => { event.preventDefault(); navigate(`/fields/${report.taskId}`) }}>字段任务 #{report.taskId}</a></dd>
      </dl>
      <section>
        <h4><ShieldCheck size={17}/>报告级结论</h4>
        <strong>{conclusion.path || '未形成分类路径'}</strong>
        <div className="grade-row"><span>报告级别</span><b>{conclusion.grade ?? '–'} 级{conclusion.gradeLevel && ` · ${conclusion.gradeLevel}`}</b></div>
        <p className="source">基线：{conclusion.baselineGrade ?? '–'} 级 · {conclusion.baselinePath || '未形成'} · 目录 {report.catalogVersion} · 规则 {report.rulesVersion}</p>
        {conclusion.mixed && <p className="notice">报告包含多个分类路径：{(conclusion.paths ?? []).join('；')}</p>}
        {(conclusion.gaps ?? []).map(gap => <p className="notice" key={gap}>{gap}</p>)}
      </section>
      <section>
        <h4><ListChecks size={16}/>调整依据</h4>
        {(conclusion.adjustments ?? []).length === 0 && <p className="muted">未触发额外调整，报告级别取字段最高级别</p>}
        {(conclusion.adjustments ?? []).map((item, index) => <div className="entry" key={`${item.ruleId}:${index}`}>
          <strong>{item.ruleId} · {item.title} · {item.effect}{item.conflictKind ? ` · ${item.conflictKind}` : ''}{item.fromGrade !== null && item.toGrade !== null && item.fromGrade !== item.toGrade ? `（${item.fromGrade} → ${item.toGrade} 级）` : ''}</strong>
          <p>{item.reason}</p><small>{item.standard}</small>
        </div>)}
      </section>
      <section>
        <h4><FileCheck2 size={16}/>证据链</h4>
        {(conclusion.evidence ?? []).map((item, index) => <div className="entry" key={`${item.kind}:${item.ref}:${index}`}>
          <strong>{item.kind} · {item.label}</strong>
          <p>{item.detail}</p>
          {item.source && <small>{item.source}</small>}
        </div>)}
      </section>
      <section>
        <h4><SlidersHorizontal size={16}/>上下文与场景</h4>
        <p className="source">{report.metadata.description || '未填写报告说明'}</p>
        {sceneKeys.map(([key, label]) => {
          const factor = report.metadata.sceneProfile?.[key]
          return factor?.value ? <div className="entry" key={key}>
            <strong>场景 · {label}：{factor.value}</strong>
            {factor.source && <p>{factor.source}</p>}
          </div> : null
        })}
        {(report.metadata.context ?? []).length === 0 && sceneKeys.every(([key]) => !report.metadata.sceneProfile?.[key]?.value) &&
          <p className="muted">未记录上下文项与场景画像</p>}
        {(report.metadata.context ?? []).map((item, index) => <div className="entry" key={index}>
          <strong>{item.kind}：{item.value}</strong>
          {item.source && <p>{item.source}</p>}
        </div>)}
        {(report.metadata.associations ?? []).map((item, index) => <div className="entry" key={`a-${index}`}>
          <strong>{item.kind} · 字段 {item.rowIds.join('、')}</strong>
          <p>{item.description || '未填写关联说明'}</p>
          {item.source && <small>{item.source}</small>}
        </div>)}
      </section>
      {ruleDiff && (ruleDiff.diff.changed || ruleDiff.preview.changedGrade || ruleDiff.preview.changedStatus) && <section>
        <h4><GitCompare size={16}/>规则版本差异</h4>
        <p className="source">冻结规则版本 {ruleDiff.diff.frozenVersion} · 当前生效规则版本 {ruleDiff.diff.currentVersion}</p>
        {(ruleDiff.diff.added ?? []).length > 0 && <p>新增规则：{(ruleDiff.diff.added ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}</p>}
        {(ruleDiff.diff.removed ?? []).length > 0 && <p>停用或变化规则：{(ruleDiff.diff.removed ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}</p>}
        {(ruleDiff.diff.unchanged ?? []).length > 0 && <p>未变化规则：{(ruleDiff.diff.unchanged ?? []).map(item => `#${item.id} ${item.name}（${item.effect}）`).join('、')}</p>}
        <p>按当前生效规则预评估：{ruleDiff.preview.grade ?? '–'} 级 · {ruleDiff.preview.status}（级别{ruleDiff.preview.changedGrade ? '变化' : '未变化'}，状态{ruleDiff.preview.changedStatus ? '变化' : '未变化'}）</p>
        <p className="muted">{ruleDiff.note}</p>
      </section>}
      <section>
        <h4><ClipboardList size={16}/>模板检查</h4>
        {!report.template ? <p className="muted">未指定报告类型模板</p> : <>
          <p className="source">模板 {report.template.name} · {report.template.version}，仅作人工核对清单，不改变报告结论</p>
          {(report.templateHints ?? []).length === 0 ? <p className="muted">模板检查项均已满足</p> :
            (report.templateHints ?? []).map(hint => <div className="entry" key={hint.code}>
              <strong>{hint.kind} · {hint.label}</strong>
              <p>{hint.message}</p>
            </div>)}
        </>}
      </section>
      <section>
        <h4><History size={16}/>复核记录</h4>
        {(report.history ?? []).length === 0 ? <p className="muted">尚未人工复核</p> :
          (report.history ?? []).map((item, index) => <div className="entry" key={index}>
            <strong>{item.decision} · {item.path || '–'} · {item.grade ?? '–'} 级</strong>
            <p>{item.reason} · {item.reviewer} · {stamp.format(new Date(item.time))}</p>
          </div>)}
      </section>
    </div>
  </aside>
}

// 报告原文面板（右栏）：上传原文或清单、后台解析任务状态与解析出的章节和表格
export function ReportSource({ report, uploading, upload, retry, review }: {
  report: Report
  uploading: boolean
  upload: (file: File | undefined) => void
  retry: (jobId: number) => void
  review: () => void
}) {
  const fileInput = useRef<HTMLInputElement>(null)
  const parseJobs = report.parseJobs ?? []
  const documents = report.documents ?? []
  return <aside aria-label="报告原文" className="details report-source">
    <div className="detail-bar">
      <h2><ScrollText size={17}/>报告原文</h2>
      <small>{documents.length ? `${documents.length} 份` : '未上传'}</small>
      <Button size="small" icon={<Upload size={14}/>} loading={uploading}
        onClick={() => fileInput.current?.click()}>上传原文</Button>
      <input ref={fileInput} type="file" aria-label="上传报告文件" hidden
        accept=".pdf,.docx,.html,.htm,.json,.csv,.xlsx,.png,.jpg,.jpeg"
        onChange={e => { upload(e.target.files?.[0]); e.target.value = '' }}/>
    </div>
    <div className="detail-body">
      <ul className="source-list">
        <li>支持 PDF、DOCX、HTML、JSON、CSV、XLSX 和 PNG/JPG 图片</li>
        <li>不保存原文件，解析结果保留页码、章节、表格与行号</li>
        <li>长文件在后台解析，可继续操作</li>
        <li>服务重启后未完成任务标为已中断</li>
        <li>扫描件和图片未配置 OCR 时标为需人工补录</li>
      </ul>
      {parseJobs.length > 0 && <section className="parse-jobs">
        <h4>后台解析任务</h4>
        {parseJobs.slice(0, 5).map(job => <div className="entry document-entry" key={`job-${job.id}`}>
          <strong>#{job.id} {job.filename} · {job.status}{job.documentStatus ? `（${job.documentStatus}）` : ''}</strong>
          <p>第 {job.attempts} 次解析{job.timeoutSeconds ? ` · 超时限制 ${job.timeoutSeconds} 秒` : ''}{job.durationMs != null ? ` · 耗时 ${(job.durationMs / 1000).toFixed(1)} 秒` : ''}</p>
          {job.startedAt && (job.status === '解析中' || job.status === '排队中') && <p className="muted">
            已用 <Elapsed start={job.startedAt} active/>，可离开页面继续执行
          </p>}
          {job.message && <p className="notice">{job.message}</p>}
          {job.retryable && <div className="report-actions">
            <Button size="small" onClick={() => retry(job.id)}>重试解析</Button>
          </div>}
        </div>)}
      </section>}
      {documents.length === 0
        ? <EmptyState icon={<FileText size={28}/>} title="尚未上传报告原文或结构化清单"/>
        : <section>
          <h4>已解析内容</h4>
          {documents.map(doc => <div className="entry document-entry" key={doc.id}>
            <strong>{doc.filename} · {doc.kind.toUpperCase()} · {doc.status}</strong>
            <p>{doc.method}{doc.pages ? ` · ${doc.pages} 页` : ''}</p>
            {(doc.issues ?? []).map(issue => <p className="notice" key={issue}>{issue}</p>)}
            {(doc.sections ?? []).length > 0 && <details>
              <summary>章节片段 {(doc.sections ?? []).length} 个</summary>
              {(doc.sections ?? []).slice(0, 20).map(item => <div className="document-item" key={item.id}>
                <strong>{item.origin === '视觉' ? '视觉描述 · ' : ''}{item.heading || '正文片段'}</strong>
                <small>{item.source}{item.page ? ` · 第 ${item.page} 页` : ''}</small>
                {item.text && <p>{item.text}</p>}
              </div>)}
              {(doc.sections ?? []).length > 20 && <p className="muted">仅显示前 20 个片段</p>}
            </details>}
            {(doc.tables ?? []).length > 0 && <details>
              <summary>表格 {(doc.tables ?? []).length} 张</summary>
              {(doc.tables ?? []).slice(0, 10).map(table => <div className="document-item" key={table.id}>
                <strong>{table.caption || '未命名表格'}</strong>
                <small>{table.source}{table.page ? ` · 第 ${table.page} 页` : ''} · {(table.rows ?? []).length} 行</small>
                {(table.headers ?? []).length > 0 && <div className="document-table-wrap">
                  <table className="document-table">
                    <thead><tr>{(table.headers ?? []).map((cell, i) => <th key={i}>{cell || '–'}</th>)}</tr></thead>
                    <tbody>{(table.rows ?? []).slice(0, 5).map((row, i) => <tr key={i}>
                      {(table.headers ?? []).map((_, j) => <td key={j}>{row[j] ?? ''}</td>)}
                    </tr>)}</tbody>
                  </table>
                </div>}
              </div>)}
              {(doc.tables ?? []).length > 10 && <p className="muted">仅显示前 10 张表</p>}
            </details>}
          </div>)}
        </section>}
    </div>
    <div className="detail-footer">
      <Button block type="primary" icon={<UserCheck size={17}/>} onClick={review}>人工复核</Button>
    </div>
  </aside>
}
