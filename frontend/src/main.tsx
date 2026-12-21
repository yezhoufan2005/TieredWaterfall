import { StrictMode, useRef, useState, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { Button, ConfigProvider, Input, Modal, Tooltip, message } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { BookOpen, Download, FileSpreadsheet, PanelRight, Search, Upload, Waves } from 'lucide-react'
import { Details, Status } from './Details'
import { ImportDialog, ReviewDialog, RuleDialog } from './Dialogs'
import { createTask, openTask, review, type Field, type RecordRow, type Review, type Task } from './api'
import { download, exportCsv } from './csv'
import './style.css'

const filters = ['全部字段', '待确认', '待复核', '已匹配', '已复核'] as const
type Filter = typeof filters[number]
type Dialog = 'import' | 'terms' | 'edit' | 'review' | 'export'

// 首次加载共享一次请求，避免 StrictMode 重复创建样例任务。
const opening = openTask()

function App() {
  const [initial, setInitial] = useState<Task>()
  const [error, setError] = useState('')
  useEffect(() => {
    opening.then(task => {
      history.replaceState(null, '', `?task=${task.id}`)
      setInitial(task)
    }).catch(e => setError(e.message))
  }, [])
  if (error) return <div className="empty" role="alert">任务加载失败：{error}<Button href="/">打开最新任务</Button></div>
  return initial ? <Workbench initial={initial}/> : <div className="empty">正在载入任务…</div>
}

function Workbench({ initial }: {initial: Task}) {
  const [task, setTask] = useState(initial)
  const { rows, name: filename, catalog: {rules} } = task
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState<Filter>('全部字段')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState(rows[0].id)
  const [showDetail, setShowDetail] = useState(false)
  const [dialog, setDialog] = useState<Dialog>()
  const [toast, context] = message.useMessage()
  const list = useRef<HTMLDivElement>(null)
  const query = search.trim().toLowerCase()
  function matches(row: RecordRow) {
    const { term, result } = row
    return [`${row.table}.${row.code}`, row.note, row.tableNote, term, result?.path]
      .join(' ').toLowerCase().includes(query)
  }
  const matched = rows.filter(matches)
  const visible = filter === '全部字段' ? matched : matched.filter(r => r.status === filter)
  const position = Math.max(0, visible.findIndex(r => r.id === selected))
  const active = visible[position]
  const close = () => { if (!busy) setDialog(undefined) }

  function focusRow(id: number) {
    requestAnimationFrame(() => {
      const button = document.getElementById(`row-${id}`)
      button?.scrollIntoView({block: 'nearest'})
      button?.focus({preventScroll: true})
    })
  }

  function select(id: number) {
    setSelected(id)
    setShowDetail(true)
    if (window.matchMedia('(max-width: 940px)').matches) {
      requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('.back')?.focus())
    } else focusRow(id)
  }

  function resetView() {
    setFilter('全部字段')
    setSearch('')
    list.current?.scrollTo(0, 0)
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

  async function load(fields: Field[], name: string) {
    const created = await createTask(fields, name)
    history.replaceState(null, '', `?task=${created.id}`)
    setTask(created)
    setSelected(fields[0].id)
    resetView()
    setShowDetail(false)
    toast.success(`已载入 ${fields.length} 个字段`)
  }

  async function save(change: Review) {
    const updated = await review(task.id, active.id, change)
    setTask({...task, rows: rows.map(r => r.id === active.id ? updated : r)})
    setSelected(active.id)
    if (filter !== '全部字段' && updated.status !== filter) setFilter('全部字段')
    if (!matches(updated)) setSearch('')
    toast.success(change.choice != null ? '已保存复核结论' : '术语已更新，分类分级已重新判定')
    requestAnimationFrame(() => {
      document.querySelector('.detail-body')?.scrollTo(0, 0)
      document.getElementById(`row-${active.id}`)?.scrollIntoView({block: 'nearest'})
    })
  }

  return <div className="app" data-detail={showDetail && !!active}>
    {context}
    <header>
      <div className="brand"><Waves size={26} strokeWidth={2.5}/>TieredWaterfall</div>
      <span className="product">水利数据分类分级</span>
      <span className="mode" title={task.catalog.version}>
        {task.catalog.version === 'reference-v1' ? '仅内置参考' : task.catalog.version.startsWith('sl323-') ? '本地标准库' : '演示目录'}
      </span>
      <Button type="text" icon={<BookOpen size={16}/>} onClick={() => setDialog('terms')}>标准与规则</Button>
    </header>
    <div className="task">
      <div className="task-label"><h1>字段核对</h1><span title={filename}><FileSpreadsheet size={16}/>{filename || '雨水情 · 合成样例'}</span></div>
      <div className="actions">
        <Button icon={<Upload size={15}/>} onClick={() => setDialog('import')}>导入清单</Button>
        <Button type="primary" icon={<Download size={16}/>} onClick={() => setDialog('export')}>导出结果</Button>
      </div>
    </div>
    <main>
      <div className="workspace">
        <div className="tools">
          <div className="filters">{filters.map(name => <button type="button" key={name} aria-pressed={name === filter}
            onClick={() => {setFilter(name); setSelected(-1); list.current?.scrollTo(0, 0)}}>{name}
            <span>{name === '全部字段' ? matched.length : matched.filter(r => r.status === name).length}</span>
          </button>)}</div>
          <Input placeholder="搜索表名、字段或术语" aria-label="搜索字段" prefix={<Search size={15}/>} allowClear
            value={search} onChange={e => {setSearch(e.target.value); setSelected(-1); list.current?.scrollTo(0, 0)}}/>
        </div>
        <div className="list" ref={list}>
          <table className="records" aria-label="字段清单">
            <thead><tr><th>来源字段</th><th>业务术语</th><th>分类路径</th><th>级别</th><th>状态</th></tr></thead>
            <tbody>{visible.map((row, i) => {
              const {term, result, status} = row
              return <tr key={row.id} aria-selected={row === active} onClick={() => select(row.id)}>
                <td><button id={`row-${row.id}`} className="field-key" onKeyDown={e => {
                  if (!['ArrowUp', 'ArrowDown'].includes(e.key)) return
                  e.preventDefault()
                  const next = visible[i + (e.key === 'ArrowUp' ? -1 : 1)]
                  if (next) select(next.id)
                }}><b>{row.code}</b><span>{row.table}</span></button></td>
                <td>{term || <span className="muted">未确认</span>}</td>
                <td>{result?.path || (term ? '待核对' : '–')}</td>
                <td>{result ? <span className="grade">{result.grade} 级{result.reference && status !== '已复核' && <small>参考</small>}</span> : '–'}</td>
                <td><Status row={row}/></td>
              </tr>
            })}</tbody>
          </table>
          {!active && <div className="empty">没有符合条件的字段<Button type="link" onClick={resetView}>清除筛选</Button></div>}
        </div>
        <div className="summary">共 {visible.length} 条<span>任务 #{task.id} · 本机已保存</span>
          {active && <Tooltip title="查看当前字段"><Button type="text" size="small" aria-label="查看当前字段" icon={<PanelRight size={15}/>} onClick={() => select(active.id)}/></Tooltip>}
        </div>
      </div>
      {active ? <Details row={active} position={position} total={visible.length}
        standard={task.catalog.fields?.[`${active.table}.${active.code}`.toUpperCase()]}
        back={() => { setShowDetail(false); focusRow(active.id) }} move={offset => select(visible[position + offset].id)}
        review={edit => setDialog(edit ? 'edit' : 'review')}/>
        : <aside className="details empty">未选择字段</aside>}
    </main>
    {dialog === 'import' && <ImportDialog busy={busy} close={close} load={(fields, name) => submit(() => load(fields, name))}/>}
    {dialog === 'terms' && <RuleDialog catalog={task.catalog} close={close}/>}
    {active && (dialog === 'edit' || dialog === 'review') && <ReviewDialog rules={rules} busy={busy} row={active} close={close} edit={dialog === 'edit'} save={change => submit(() => save(change))}/>}
    <Modal title="导出结果" open={dialog === 'export'} onCancel={close} cancelText="取消" okText="导出全部 CSV"
      onOk={() => {download('字段核对结果.csv', exportCsv(rows, task.catalog.version)); close()}}>
      <p>全部 {rows.length} 个字段 · 本地目录 {task.catalog.version}</p>
      <Button href={`/api/tasks/${task.id}/export`} icon={<Download size={15}/>} onClick={close}>下载全部 XLSX</Button>
      {rows.length !== visible.length && <Button disabled={!visible.length} onClick={() => {
        download('筛选结果.csv', exportCsv(visible, task.catalog.version)); close()
      }}>仅导出当前筛选的 {visible.length} 条</Button>}
    </Modal>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode>
  <ConfigProvider locale={zhCN} theme={{token: { colorPrimary: '#08796e', borderRadius: 6, controlHeight: 35,
    fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif' }}}>
    <App/>
  </ConfigProvider>
</StrictMode>)
