import { useEffect, useState } from 'react'
import type { DatePicker } from 'antd'
import { useRefresh } from './refresh'

export type RangeValue = React.ComponentProps<typeof DatePicker.RangePicker>['value']

type Toast = { error: (text: string) => void; success: (text: string) => void }

// 字段任务与报告任务列表共用的状态：加载、搜索、时间筛选、选中与分页
// 业务筛选（状态、类型）留在各自页面，避免把两类列表的列语义混在一起
export function useListPage<T extends { id: number }>(load: () => Promise<T[]>, failure: string) {
  const [items, setItems] = useState<T[]>()
  const [error, setError] = useState('')
  const [query, setQueryValue] = useState('')
  const [range, setRangeValue] = useState<RangeValue>(null)
  const [checked, setChecked] = useState<number[]>([])
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [deleting, setDeleting] = useState(false)

  function reload() {
    load().then(next => {
      setError('')
      setItems(next)
      setChecked(current => current.filter(id => next.some(item => item.id === id)))
    }).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : failure))
  }
  useRefresh(reload)
  useEffect(reload, []) // eslint-disable-line react-hooks/exhaustive-deps

  function setQuery(value: string) {
    setQueryValue(value)
    setPage(1)
  }
  function setRange(value: RangeValue) {
    setRangeValue(value)
    setPage(1)
  }
  function clearFilters() {
    setQueryValue('')
    setRangeValue(null)
    setPage(1)
  }
  function resetPage() {
    setPage(1)
  }
  function inRange(createdAt: string | null | undefined) {
    const start = range?.[0]?.startOf('day').valueOf()
    const end = range?.[1]?.endOf('day').valueOf()
    if (start === undefined || end === undefined || !createdAt) return true
    const created = new Date(createdAt).getTime()
    return created >= start && created <= end
  }

  function slice(visible: T[]) {
    const pages = Math.max(1, Math.ceil(visible.length / pageSize))
    const current = Math.min(page, pages)
    const rows = visible.slice((current - 1) * pageSize, current * pageSize)
    const ids = rows.map(item => item.id)
    const allChecked = ids.length > 0 && ids.every(id => checked.includes(id))
    const someChecked = !allChecked && ids.some(id => checked.includes(id))
    return { rows, ids, current, total: visible.length, allChecked, someChecked }
  }
  function toggleAll(next: boolean, ids: number[]) {
    setChecked(current => next
      ? Array.from(new Set([...current, ...ids]))
      : current.filter(id => !ids.includes(id)))
  }
  function toggleOne(id: number, next: boolean) {
    setChecked(current => next ? [...current, id] : current.filter(item => item !== id))
  }
  function changePage(next: number, size: number) {
    setPage(size !== pageSize ? 1 : next)
    setPageSize(size)
  }

  async function remove(ids: number[], removeOne: (id: number) => Promise<unknown>, label: string, toast: Toast) {
    if (!ids.length) return
    setDeleting(true)
    const results = await Promise.allSettled(ids.map(id => removeOne(id)))
    const failed = results.filter((item): item is PromiseRejectedResult => item.status === 'rejected')
    setChecked(current => current.filter(id => !ids.includes(id)))
    reload()
    if (failed.length) {
      toast.error(`删除失败 ${failed.length} 个：${failed[0].reason instanceof Error ? failed[0].reason.message : '请求失败'}`)
    } else {
      toast.success(ids.length > 1 ? `已删除 ${ids.length} 个${label}` : `已删除${label}`)
    }
    setDeleting(false)
  }

  return {
    items, error, query, setQuery, range, setRange, clearFilters, resetPage, inRange,
    checked, setChecked, deleting, remove,
    pageSize, slice, toggleAll, toggleOne, changePage, reload,
  }
}
