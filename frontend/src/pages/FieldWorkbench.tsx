import { useEffect, useRef, useState } from 'react'
import { Button, Checkbox, Modal, Pagination, Radio, Tooltip, message } from 'antd'
import { Bot, Download, FileSpreadsheet, Keyboard, Lightbulb, PanelRight } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { navigate } from '../app/router'
import { useRefresh } from '../app/refresh'
import { Details } from '../features/fields/FieldDetail'
import { ApproveDialog, ReviewDialog } from '../features/fields/FieldDialogs'
import {
  adopt, adoptBatch, approveRule, baseVersion, cancelRun, createTask, getModel, getTask, review, reviewBatch, runStatus, startRun, taskExportUrl,
  type Approval, type Field, type RecordRow, type Review, type RunState, type Task,
} from '../lib/api'
import { BatchAdoptDialog, BatchReviewDialog } from '../features/fields/BatchDialogs'
import { DialogActions } from '../components/dialog'
import { download, downloadUrl, exportCsv } from '../lib/csv'
import { Guide, steps } from '../features/fields/FieldGuide'
import { AdoptDialog, ModelDialog, SuggestionView, passed } from '../features/fields/ModelAssist'
import { samples } from '../lib/samples'
import { compileSearch, searchCells } from '../lib/search'
import { EmptyState, Loading, SearchInput, StatusTag } from '../components/ui'

const filters = ['全部字段', '待确认', '待复核', '已匹配', '已复核'] as const
type Filter = typeof filters[number]
// 待复核按原因细分：参考值待核实、同名或多条规则待消歧、规则库无条目待补充依据
const reasons = ['全部原因', '仅标准参考', '同名候选', '多条规则', '无适用规则'] as const
type Reason = typeof reasons[number]
type Dialog = 'edit' | 'review' | 'export' | 'keys' | 'model' | 'adopt' | 'approve' | 'batchReview' | 'batchAdopt'
// 全量 1,272 行一次渲染时切换筛选约 0.3 秒，分页后保持即时响应
const PAGE_SIZE = 100
const shortcuts = [
  ['J / ↓', '下一条'], ['K / ↑', '上一条'], ['/', '搜索'], ['R', '人工复核或补充业务术语'],
  ['E', '修正业务术语'], ['Q', '勾选或取消当前字段'], ['Esc', '窄屏时返回清单'], ['⌘+K / Ctrl+K', '命令面板'], ['?', '快捷键说明'],
]

const pick = <T extends string>(options: readonly T[], value: string | null) =>
  options.find(option => option === value) ?? options[0]

// 查询参数中的非负整数；非法值返回 undefined，由调用方回退默认
function positiveInt(value: string | null): number | undefined {
  if (value === null || value === '') return undefined
  const number = Number(value)
  return Number.isInteger(number) && number >= 0 ? number : undefined
}

export function FieldWorkbenchPage({ taskId }: { taskId: number }) {
  const [task, setTask] = useState<Task>()
  const [error, setError] = useState('')
  useEffect(() => {
    let stopped = false
    getTask(taskId).then(value => { if (!stopped) setTask(value) })
      .catch(failure => { if (!stopped) setError(failure instanceof Error ? failure.message : '任务加载失败') })
    return () => { stopped = true }
  }, [taskId])
  if (error) return <AppShell route={{ page: 'field', id: taskId }} crumbs={[{ label: '字段任务', to: '/fields' }, { label: '加载失败' }]}>
    <div className="page"><div role="alert">
      <EmptyState icon={<FileSpreadsheet size={28}/>} title={`任务加载失败：${error}`}
        action={<Button onClick={() => navigate('/fields')}>返回字段任务</Button>}/>
    </div></div>
  </AppShell>
  if (!task) return <AppShell route={{ page: 'field', id: taskId }} crumbs={[{ label: '字段任务', to: '/fields' }, { label: '加载中' }]}>
    <Loading text="正在载入任务…" className="page-loading"/>
  </AppShell>
  return <Workbench initial={task}/>
}

function Workbench({ initial }: {initial: Task}) {
  const [params] = useState(() => new URLSearchParams(location.search))
  const [task, setTask] = useState(initial)
  const { rows, name: filename, catalog: {rules} } = task
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState<Filter>(pick(filters, params.get('status')))
  const [reason, setReason] = useState<Reason>(pick(reasons, params.get('reason')))
  const [page, setPage] = useState(() => positiveInt(params.get('page')) ?? 1)
  const [search, setSearch] = useState(params.get('q') ?? '')
  const [guide, setGuide] = useState<number | null>(() => {
    const step = positiveInt(params.get('guide'))
    return step !== undefined && baseVersion(initial.catalog) === 'demo-v1' ? Math.min(steps.length - 1, step) : null
  })
  // 从演示链接进入且未指定行时，选中该步骤的样例行
  const [selected, setSelected] = useState(() => {
    const step = guide === null ? undefined : steps[guide]
    const row = step && rows.find(r => r.table === step.table && r.code === step.code)
    return positiveInt(params.get('row')) ?? row?.id ?? rows[0].id
  })
  const [showDetail, setShowDetail] = useState(false)
  const [checked, setChecked] = useState<number[]>([])
  const [dialog, setDialog] = useState<Dialog>()
  const [reload, setReload] = useState(0)
  // 本地复核/采纳后递增；异步拉回的服务端行数据若在本地修改之前发出则丢弃，避免覆盖刚做的操作
  const localSeq = useRef(0)
  function applyServerTask(fresh: Task) {
    setTask(old => old.id === fresh.id ? { ...old, rows: fresh.rows, suggestions: fresh.suggestions } : old)
  }
  useRefresh(() => setReload(value => value + 1))
  useEffect(() => {
    if (!reload) return
    const seq = localSeq.current
    let stopped = false
    getTask(task.id).then(fresh => { if (!stopped && localSeq.current === seq) applyServerTask(fresh) }).catch(() => {})
    return () => { stopped = true }
  }, [reload, task.id])
  const [run, setRun] = useState<RunState | null>(null)
  const [configured, setConfigured] = useState(false)
  const [toast, context] = message.useMessage()
  const list = useRef<HTMLDivElement>(null)
  const guideRef = useRef<number | null>(guide)
  const matcher = compileSearch(search)
  function matches(row: RecordRow) {
    if (!matcher) return true
    const { term, result } = row
    return matcher(searchCells(`${row.table}.${row.code}`, row.note, row.tableNote, term, result?.path))
  }
  const matched = rows.filter(matches)
  const byStatus = filter === '全部字段' ? matched : matched.filter(r => r.status === filter)
  const visible = filter !== '待复核' || reason === '全部原因' ? byStatus : byStatus.filter(r => r.reason === reason)
  const pages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE))
  const current = Math.min(page, pages)
  const shown = visible.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE)
  const index = visible.findIndex(r => r.id === selected)
  // 未选中或选中行不在当前页时，详情跟随本页第一行
  const position = index >= 0 && Math.floor(index / PAGE_SIZE) + 1 === current ? index : (current - 1) * PAGE_SIZE
  const active = visible[position]
  const close = () => { if (!busy) setDialog(undefined) }

  useEffect(() => {
    const next = new URLSearchParams()
    if (filter !== '全部字段') next.set('status', filter)
    if (filter === '待复核' && reason !== '全部原因') next.set('reason', reason)
    if (search) next.set('q', search)
    if (current > 1) next.set('page', String(current))
    if (active) next.set('row', String(active.id))
    if (guide !== null) next.set('guide', String(guide))
    const query = next.toString()
    history.replaceState(null, '', `/fields/${task.id}${query ? `?${query}` : ''}`)
  }, [task.id, filter, reason, search, current, active, guide])

  useEffect(() => { getModel().then(s => setConfigured(s.configured)).catch(() => setConfigured(false)) }, [])

  // 运行中每 2 秒刷新进度，完成数变化时重新载入任务以取得新建议
  const running = run?.status === '运行中'
  const progress = run ? run.done + run.skipped : 0
  useEffect(() => {
    let stopped = false
    runStatus(task.id).then(state => { if (!stopped) setRun(state) }).catch(() => {})
    return () => { stopped = true }
  }, [task.id])
  useEffect(() => {
    if (!running) return
    const timer = setTimeout(() => runStatus(task.id).then(setRun).catch(() => {}), 2000)
    return () => clearTimeout(timer)
  }, [task.id, running, run])
  // 批次因断网、鉴权或预算停止时提示原因，正常完成不打扰
  const last = useRef(run?.status)
  useEffect(() => {
    if (last.current === '运行中' && run && ['已中断', '预算用尽'].includes(run.status)) toast.warning(run.message || `模型批次${run.status}`)
    last.current = run?.status
  }, [run, toast])
  useEffect(() => {
    if (!run || run.taskId !== task.id) return
    const seq = localSeq.current
    let stopped = false
    getTask(task.id).then(fresh => { if (!stopped && localSeq.current === seq) applyServerTask(fresh) }).catch(() => {})
    return () => { stopped = true }
  }, [task.id, progress, run?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  // 首次进入时把恢复的选中行滚到可见处
  useEffect(() => {
    document.getElementById(`row-${selected}`)?.scrollIntoView({block: 'nearest'})
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function focusRow(id: number) {
    requestAnimationFrame(() => {
      const row = document.getElementById(`row-${id}`)
      row?.scrollIntoView({block: 'nearest'})
      row?.querySelector<HTMLButtonElement>('button')?.focus({preventScroll: true})
    })
  }

  function select(id: number) {
    // 只有用户主动选择行才记录为已查看字段依据，自动选中首行不算
    try { localStorage.setItem('tw.home.viewed', '1') } catch { /* 浏览器禁用存储时忽略 */ }
    setSelected(id)
    const at = visible.findIndex(r => r.id === id)
    if (at >= 0) setPage(Math.floor(at / PAGE_SIZE) + 1)
    setShowDetail(true)
    if (window.matchMedia('(max-width: 940px)').matches) {
      requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('.back')?.focus())
    } else focusRow(id)
  }

  function resetView() {
    setFilter('全部字段')
    setReason('全部原因')
    setSearch('')
    setPage(1)
    list.current?.scrollTo(0, 0)
  }

  // 筛选或搜索变化后回到第一页，并取消当前选择
  function refine(change: () => void) {
    change()
    setSelected(-1)
    setChecked([])
    setPage(1)
    list.current?.scrollTo(0, 0)
  }

  const checkedSet = new Set(checked)
  const checkedRows = rows.filter(row => checkedSet.has(row.id))
  const pageChecked = shown.length > 0 && shown.every(row => checkedSet.has(row.id))
  function toggleChecked(id: number) {
    setChecked(list => list.includes(id) ? list.filter(value => value !== id) : [...list, id])
  }
  function togglePage() {
    const ids = shown.map(row => row.id)
    setChecked(list => pageChecked
      ? list.filter(id => !ids.includes(id))
      : [...new Set([...list, ...ids])])
  }

  async function submit(action: () => Promise<void>) {
    setBusy(true)
    try {
      await action()
      setDialog(undefined)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '请求失败')
    } finally {
      setBusy(false)
    }
  }

  async function load(fields: Field[], name: string, tendencies = false) {
    const created = await createTask(fields, name, tendencies)
    localSeq.current += 1
    setTask(created)
    setRun(null)
    setSelected(fields[0].id)
    setChecked([])
    resetView()
    setShowDetail(false)
    guideRef.current = null
    setGuide(null)
    toast.success(`已载入 ${fields.length} 个字段`)
    return created
  }

  // 演示步骤选中对应样例行，并清除筛选保证该行可见。不抢占焦点，便于连续点“下一步”
  function show(step: number, source = rows) {
    const { table, code } = steps[step]
    const row = source.find(r => r.table === table && r.code === code)
    resetView()
    guideRef.current = step
    setGuide(step)
    if (!row) return
    setSelected(row.id)
    setShowDetail(true)
    requestAnimationFrame(() => document.getElementById(`row-${row.id}`)?.scrollIntoView({block: 'nearest'}))
  }

  function moveGuide(delta: number) {
    if (guideRef.current === null) return
    show(Math.min(steps.length - 1, Math.max(0, guideRef.current + delta)))
  }

  function exitGuide() {
    guideRef.current = null
    setGuide(null)
  }

  async function startGuide(fresh = false) {
    if (!fresh && baseVersion(task.catalog) === 'demo-v1') return show(0)
    setBusy(true)
    try {
      show(0, (await load(samples, '')).rows)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '请求失败')
    } finally {
      setBusy(false)
    }
  }

  async function generate(ids: number[] | null, retry: boolean) {
    setBusy(true)
    try {
      setRun(await startRun(task.id, ids, retry))
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '请求失败')
    } finally {
      setBusy(false)
    }
  }

  async function stop() {
    try {
      await cancelRun(task.id)
      setRun(await runStatus(task.id))
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '请求失败')
    }
  }

  async function batch(ids: number[], reason: string) {
    const { adopted, skipped } = await adoptBatch(task.id, ids, reason)
    localSeq.current += 1
    const changed = new Map(adopted.map(r => [r.id, r]))
    setTask(old => ({...old, rows: old.rows.map(r => changed.get(r.id) ?? r)}))
    const left = Object.keys(skipped).length
    toast.success(`已采纳 ${adopted.length} 条${left ? `，${left} 条未采纳：${[...new Set(Object.values(skipped))].join('、')}` : ''}`)
  }

  async function batchReview(path: string, grade: number, reason: string) {
    const { reviewed, skipped } = await reviewBatch(task.id, checked, path, grade, reason)
    localSeq.current += 1
    const changed = new Map(reviewed.map(r => [r.id, r]))
    setTask(old => ({...old, rows: old.rows.map(r => changed.get(r.id) ?? r)}))
    setChecked([])
    const left = Object.keys(skipped).length
    toast.success(`已批量复核 ${reviewed.length} 条${left ? `，${left} 条跳过：${[...new Set(Object.values(skipped))].join('、')}` : ''}`)
  }

  async function approve(approval: Approval) {
    const rule = await approveRule(task.id, active.id, approval)
    toast.success(`已批准项目规则 #${rule.id}，之后新建的任务生效`)
  }

  async function save(change: Review, adoptReason?: string) {
    const updated = adoptReason === undefined
      ? await review(task.id, active.id, change)
      : await adopt(task.id, active.id, active.history.length, adoptReason)
    localSeq.current += 1
    const rowsNext = rows.map(r => r.id === active.id ? updated : r)
    setTask(old => ({...old, rows: rowsNext}))
    // 保留筛选和页码。复核后不再符合当前筛选时转到原位置的下一条，便于逐条处理
    const leaves = (filter !== '全部字段' && updated.status !== filter)
      || (filter === '待复核' && reason !== '全部原因' && updated.reason !== reason) || !matches(updated)
    let next: RecordRow | undefined = updated
    if (leaves) {
      const remaining = rowsNext.filter(r => (filter === '全部字段' || r.status === filter)
        && (filter !== '待复核' || reason === '全部原因' || r.reason === reason) && matches(r))
      const at = Math.min(position, remaining.length - 1)
      next = at >= 0 ? remaining[at] : undefined
      // 跨页时跟随下一条所在页，避免选中项落到其他页
      if (next) setPage(Math.floor(at / PAGE_SIZE) + 1)
    }
    setSelected(next?.id ?? -1)
    const saved = updated.status === '已复核' ? '已保存复核结论' : '术语已更新，分类分级已重新判定'
    toast.success(leaves ? `${saved}，该字段已移出当前筛选` : saved)
    requestAnimationFrame(() => {
      document.querySelector('.detail-body')?.scrollTo(0, 0)
      if (next) focusRow(next.id)
    })
  }

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const target = e.target as HTMLElement
      if (dialog || e.ctrlKey || e.metaKey || e.altKey || target.closest('input, textarea, select, [contenteditable=true]')) return
      // 行内按钮已处理方向键，这里只补充字母键，避免重复移动
      const offset = { j: 1, k: -1 }[e.key]
      if (offset && active) {
        const next = visible[position + offset]
        if (next) select(next.id)
      } else if (e.key === '/') {
        document.querySelector<HTMLInputElement>('[aria-label="搜索字段"]')?.focus()
      } else if ((e.key === 'r' || e.key === 'e') && active) {
        setDialog(e.key === 'e' || !active.candidates.length ? 'edit' : 'review')
      } else if (e.key === 'q' && active) {
        toggleChecked(active.id)
      } else if (e.key === 'Escape' && showDetail && window.matchMedia('(max-width: 940px)').matches) {
        setShowDetail(false)
        if (active) focusRow(active.id)
      } else if (e.key === '?') {
        setDialog('keys')
      } else return
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  return <AppShell route={{ page: 'field', id: task.id }} crumbs={[{ label: '字段任务', to: '/fields' }, { label: `#${task.id} ${filename || '雨水情 · 合成样例'}` }]}>
    <div className="page workbench" data-detail={showDetail && !!active}>
      {context}
      <div className="task">
        <div className="task-label"><h1>#{task.id} {filename || '雨水情 · 合成样例'}</h1><span className="muted">目录 {task.catalog.version}</span></div>
        <div className="actions">
          <Button icon={<Lightbulb size={15}/>} onClick={() => void startGuide()}>演示引导</Button>
          <Button icon={<Bot size={15}/>} onClick={() => setDialog('model')}>
            模型建议{running ? ` ${progress}/${run.total}` : passed(task).length ? ` · ${passed(task).length} 条可采纳` : ''}</Button>
          <Button type="primary" icon={<Download size={16}/>} onClick={() => setDialog('export')}>导出字段</Button>
        </div>
      </div>
      {guide !== null && baseVersion(task.catalog) === 'demo-v1' && <Guide step={guide} rows={rows}
        go={moveGuide} reset={() => startGuide(true)} exit={exitGuide}/>}
      <main>
        <div className="workspace">
          <div className="tools">
            <div className="filters overview" role="region" aria-label="概览指标">{filters.map(name => <button type="button" key={name} aria-pressed={name === filter}
              onClick={() => refine(() => {setFilter(name); setReason('全部原因')})}>{name}
              <span>{name === '全部字段' ? matched.length : matched.filter(r => r.status === name).length}</span>
            </button>)}</div>
            <SearchInput placeholder="表名、字段或术语" label="搜索字段" value={search} onChange={value => refine(() => setSearch(value))}/>
          </div>
          {filter === '待复核' && <div className="reasons" role="group" aria-label="待复核原因">{reasons.map(name =>
            <button type="button" key={name} aria-pressed={name === reason} onClick={() => refine(() => setReason(name))}>{name}
              <span>{name === '全部原因' ? byStatus.length : byStatus.filter(r => r.reason === name).length}</span>
            </button>)}</div>}
          <div className="list" ref={list}>
            <table className="records" aria-label="字段清单">
              <thead><tr>
                <th className="check-col"><Checkbox aria-label="选择本页字段" checked={pageChecked}
                  indeterminate={!pageChecked && shown.some(row => checkedSet.has(row.id))}
                  onChange={togglePage}/></th>
                <th>来源字段</th><th>业务术语</th><th>分类路径</th><th>级别</th><th>状态</th></tr></thead>
              <tbody>{shown.map(row => {
                const {term, result, status} = row
                return <tr key={row.id} id={`row-${row.id}`} aria-selected={row === active} onClick={() => select(row.id)}>
                  <td className="check-col" onClick={e => e.stopPropagation()}>
                    <Checkbox aria-label={`选择 ${row.table}.${row.code}`} checked={checkedSet.has(row.id)}
                      onChange={() => toggleChecked(row.id)}/>
                  </td>
                  <td><button className="field-key" onKeyDown={e => {
                    if (!['ArrowUp', 'ArrowDown'].includes(e.key)) return
                    e.preventDefault()
                    const next = visible[visible.indexOf(row) + (e.key === 'ArrowUp' ? -1 : 1)]
                    if (next) select(next.id)
                  }}><b>{row.code}</b><span>{row.table}</span></button></td>
                  <td>{term || <span className="muted">未确认</span>}</td>
                  <td>{result?.path || (term ? '待核对' : '–')}</td>
                  <td>{result ? <span className="grade">{result.grade} 级{result.reference && status !== '已复核' && <small>参考</small>}</span> : '–'}</td>
                  <td><StatusTag status={row.status}/>{row.reason && <small className="reason">{row.reason}</small>}</td>
                </tr>
              })}</tbody>
            </table>
            {!active && <EmptyState icon={<FileSpreadsheet size={28}/>} title="没有符合条件的字段" action={<Button onClick={resetView}>清除筛选</Button>}/>}
          </div>
          {checked.length > 0 && <div className="batch-bar" role="region" aria-label="批量操作">
            <span>已选 {checked.length} 条</span>
            <Button size="small" onClick={() => setDialog('batchAdopt')}>批量采纳</Button>
            <Button size="small" onClick={() => setDialog('batchReview')}>批量复核</Button>
            <Button size="small" onClick={() => {download(`所选字段-${checked.length}条.csv`, exportCsv(checkedRows, task.catalog.version)); markExported()}}>导出所选</Button>
            <Button size="small" type="text" onClick={() => setChecked([])}>清除选择</Button>
          </div>}
          <div className="summary">共 {visible.length} 条
            <Pagination simple size="small" hideOnSinglePage showSizeChanger={false} current={current} pageSize={PAGE_SIZE} total={visible.length}
              onChange={next => {setPage(next); setSelected(-1); list.current?.scrollTo(0, 0)}}/>
            <span>任务 #{task.id} · 本机已保存</span>
            <Tooltip title="快捷键（?）"><Button className="icon-button" type="text" size="small" aria-label="快捷键" icon={<Keyboard size={15}/>} onClick={() => setDialog('keys')}/></Tooltip>
            {active && <Tooltip title="查看当前字段"><Button className="icon-button" type="text" size="small" aria-label="查看当前字段" icon={<PanelRight size={15}/>} onClick={() => select(active.id)}/></Tooltip>}
          </div>
        </div>
        {active ? <Details row={active} position={position} total={visible.length}
          standard={task.catalog.fields?.[`${active.table}.${active.code}`.toUpperCase()]}
          back={() => { setShowDetail(false); focusRow(active.id) }} move={offset => select(visible[position + offset].id)}
          review={edit => setDialog(edit ? 'edit' : 'review')} approve={() => setDialog('approve')}
          model={<SuggestionView key={active.id} task={task} row={active} suggestion={task.suggestions?.[active.id]}
            configured={configured} running={running || busy} generate={() => generate([active.id], true)}
            adopt={() => setDialog('adopt')}/>}/>
          : <aside className="details empty">未选择字段</aside>}
      </main>
      {dialog === 'model' && <ModelDialog task={task} run={run} busy={busy} close={close}
        start={(ids, retry) => void generate(ids, retry)} cancel={() => void stop()} batch={(ids, reason) => submit(() => batch(ids, reason))}/>}
      {active && dialog === 'adopt' && task.suggestions?.[active.id] && <AdoptDialog row={active} suggestion={task.suggestions[active.id]}
        busy={busy} close={close} save={reason => submit(() => save({version: active.history.length, term: active.term, reason}, reason))}/>}
      {active && dialog === 'approve' && <ApproveDialog row={active} busy={busy} close={close} save={approval => submit(() => approve(approval))}/>}
      {active && (dialog === 'edit' || dialog === 'review') && <ReviewDialog rules={rules} busy={busy} row={active} close={close} edit={dialog === 'edit'} save={change => submit(() => save(change))}/>}
      {dialog === 'batchReview' && <BatchReviewDialog rows={checkedRows} busy={busy} close={close}
        apply={(path, grade, reason) => submit(() => batchReview(path, grade, reason))}/>}
      {dialog === 'batchAdopt' && <BatchAdoptDialog rows={checkedRows} ready={passed(task).map(r => r.id)} busy={busy} close={close}
        apply={(ids, reason) => submit(() => batch(ids, reason))}/>}
      <Modal centered title="快捷键" open={dialog === 'keys'} onCancel={close} footer={null} width={420}>
        <p className="muted">在清单或详情中使用，输入框内不生效</p>
        <dl className="keys">{shortcuts.map(([key, action]) => <div key={key}><dt><kbd>{key}</kbd></dt><dd>{action}</dd></div>)}</dl>
      </Modal>
      <ExportFieldsDialog open={dialog === 'export'} task={task} rows={rows} visible={visible} checkedRows={checkedRows} close={close}/>
    </div>
  </AppShell>
}

// 首次使用清单记录已完成的引导步骤，只存本机浏览器，不上传
function markExported() {
  try { localStorage.setItem('tw.home.exported', '1') } catch { /* 浏览器禁用存储时忽略 */ }
}

type ExportScope = 'all' | 'filtered' | 'selected'
type ExportFormat = 'csv' | 'xlsx'

// 导出字段：范围和格式分开选择；CSV 在本机生成，XLSX 由后端按同一范围生成
function ExportFieldsDialog({ open, task, rows, visible, checkedRows, close }: {
  open: boolean
  task: Task
  rows: RecordRow[]
  visible: RecordRow[]
  checkedRows: RecordRow[]
  close: () => void
}) {
  const [scope, setScope] = useState<ExportScope>('all')
  const [format, setFormat] = useState<ExportFormat>('csv')
  const filtered = rows.length !== visible.length
  const effectiveScope: ExportScope = scope === 'filtered' && !visible.length ? 'all'
    : scope === 'selected' && !checkedRows.length ? 'all' : scope
  const picked = effectiveScope === 'filtered' ? visible : effectiveScope === 'selected' ? checkedRows : rows
  function exportNow() {
    if (format === 'csv') {
      const name = effectiveScope === 'all' ? '字段核对结果.csv'
        : effectiveScope === 'filtered' ? `筛选结果-${picked.length}条.csv` : `所选字段-${picked.length}条.csv`
      download(name, exportCsv(picked, task.catalog.version))
    } else {
      downloadUrl(taskExportUrl(task.id, effectiveScope === 'all' ? undefined : picked.map(row => row.id)))
    }
    markExported()
    close()
  }
  return <Modal centered title="导出字段" open={open} onCancel={close}
    footer={<DialogActions><Button type="primary" icon={<Download size={15}/>} onClick={exportNow}>导出 {picked.length} 条</Button></DialogActions>}>
    <p className="muted">本地目录 {task.catalog.version} · 包含状态、待复核原因、依据与复核说明列</p>
    <div className="export-options">
      <fieldset>
        <legend>导出范围</legend>
        <Radio.Group value={effectiveScope} onChange={e => setScope(e.target.value)}>
          <Radio value="all">全部 {rows.length} 个字段</Radio>
          <Radio value="filtered" disabled={!visible.length}>
            当前筛选的 {visible.length} 个字段{!filtered && '（当前展示全部）'}
          </Radio>
          <Radio value="selected" disabled={!checkedRows.length}>所选 {checkedRows.length} 个字段</Radio>
        </Radio.Group>
      </fieldset>
      <fieldset>
        <legend>导出格式</legend>
        <Radio.Group value={format} onChange={e => setFormat(e.target.value)}>
          <Radio value="csv">CSV<small>本机直接生成，便于二次处理</small></Radio>
          <Radio value="xlsx">XLSX<small>由后端生成，列宽自动调整并带筛选表头</small></Radio>
        </Radio.Group>
      </fieldset>
    </div>
  </Modal>
}
