import createClient from 'openapi-fetch'
import type { components, paths } from './schema'
import { samples } from './samples'

type Schemas = components['schemas']
export type Field = Schemas['Metadata']
export type RecordRow = Schemas['RecordRow']
export type Review = Schemas['ReviewRequest']
export type Task = Schemas['Task']
export type TaskSummary = Schemas['TaskSummary']
export type Rules = Schemas['Catalog']['rules']

const api = createClient<paths>()

function unwrap<T>(response: { data?: T; error?: unknown; response: Response }): T {
  if (response.data !== undefined) return response.data
  const detail = (response.error as {detail?: unknown})?.detail
  throw new Error(typeof detail === 'string' ? detail : `请求失败（${response.response.status}），请检查输入或服务状态`)
}

export async function createTask(fields: Field[], name: string): Promise<Task> {
  return unwrap(await api.POST('/api/tasks', { body: { fields, demo: !name, name: name || '雨水情 · 合成样例' } }))
}

export async function openTask(): Promise<Task> {
  const id = new URLSearchParams(location.search).get('task')
  if (id) return unwrap(await api.GET('/api/tasks/{task_id}', { params: { path: { task_id: Number(id) } } }))
  return unwrap(await api.GET('/api/tasks/latest')) ?? createTask(samples, '')
}

export async function listTasks(): Promise<TaskSummary[]> {
  return unwrap(await api.GET('/api/tasks', { params: { query: { limit: 30 } } }))
}

export async function review(task_id: number, row_id: number, body: Review): Promise<RecordRow> {
  return unwrap(await api.POST('/api/tasks/{task_id}/rows/{row_id}/reviews', {
    params: { path: { task_id, row_id } }, body,
  }))
}

export async function previewExcel(file: File): Promise<Schemas['Preview']> {
  return unwrap(await api.POST('/api/preview', {
    body: { file: file.name },
    bodySerializer: () => {
      const form = new FormData()
      form.append('file', file)
      return form
    },
  }))
}
