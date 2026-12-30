import { describe, expect, it } from 'vitest'
import { parseRoute } from './router'

describe('parseRoute', () => {
  it('resolves product routes', () => {
    expect(parseRoute('/', '')).toEqual({ route: { page: 'home' } })
    expect(parseRoute('/fields', '')).toEqual({ route: { page: 'fields' } })
    expect(parseRoute('/fields/12', '')).toEqual({ route: { page: 'field', id: 12 } })
    expect(parseRoute('/reports', '')).toEqual({ route: { page: 'reports' } })
    expect(parseRoute('/reports/4', '')).toEqual({ route: { page: 'report', id: 4 } })
    expect(parseRoute('/rules', '')).toEqual({ route: { page: 'rules', tab: 'catalog' }, redirect: '/rules/catalog' })
    expect(parseRoute('/rules/diff', '')).toEqual({ route: { page: 'rules', tab: 'diff' } })
    expect(parseRoute('/model', '')).toEqual({ route: { page: 'model', tab: 'service' }, redirect: '/model/service' })
    expect(parseRoute('/model/evaluation', '')).toEqual({ route: { page: 'model', tab: 'evaluation' } })
    expect(parseRoute('/history', '')).toEqual({ route: { page: 'fields' }, redirect: '/fields' })
    expect(parseRoute('/demo', '')).toEqual({ route: { page: 'home' }, redirect: '/' })
  })

  it('redirects legacy field links and keeps workbench query', () => {
    expect(parseRoute('/', '?task=7&status=待复核&reason=同名候选&q=Z&page=2&row=3&guide=1')).toEqual({
      route: { page: 'field', id: 7 },
      redirect: '/fields/7?status=%E5%BE%85%E5%A4%8D%E6%A0%B8&reason=%E5%90%8C%E5%90%8D%E5%80%99%E9%80%89&q=Z&page=2&row=3&guide=1',
    })
    expect(parseRoute('/', '?task=7&view=unknown')).toEqual({
      route: { page: 'field', id: 7 },
      redirect: '/fields/7',
    })
  })

  it('redirects legacy report links and keeps task context', () => {
    expect(parseRoute('/', '?task=5&view=reports&report=2')).toEqual({
      route: { page: 'report', id: 2 },
      redirect: '/reports/2?task=5',
    })
    expect(parseRoute('/', '?task=5&view=reports')).toEqual({
      route: { page: 'reports' },
      redirect: '/reports?task=5',
    })
  })

  it('rejects invalid ids and unknown paths', () => {
    expect(parseRoute('/fields/abc', '')).toEqual({ route: { page: 'fields' }, redirect: '/fields' })
    expect(parseRoute('/reports/0', '')).toEqual({ route: { page: 'reports' }, redirect: '/reports' })
    expect(parseRoute('/unknown', '')).toEqual({ route: { page: 'home' }, redirect: '/' })
  })
})
