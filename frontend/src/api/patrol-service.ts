import { request } from './client'

/** 高湿巡查派工接口；动作回执统一为 { ok, entry, message }。 */
const BASE = '/api/patrol'

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(`${BASE}${path}`, init)
  const body = await response.json().catch(() => ({ detail: '接口返回无法解析' }))
  if (!response.ok) throw new Error(body.detail || body.message || '巡查接口请求失败')
  return body as T
}

export type PatrolRow = Record<string, any>

export function fetchAlerts() {
  return json<{ items: Record<string, unknown>[]; total: number }>('/alerts')
}

export function fetchZoneMap(alertId: number) {
  return json<Record<string, any>>(`/alerts/${alertId}/zone-map`)
}

export function fetchDispatches(round?: string) {
  const suffix = round ? `?round=${encodeURIComponent(round)}` : ''
  return json<{ items: Record<string, any>[]; total: number }>(`/dispatches${suffix}`)
}

export function fetchDispatch(id: number) {
  return json<Record<string, any>>(`/dispatches/${id}`)
}

export function issueDispatch(values: Record<string, unknown>) {
  return json<Record<string, any>>('/dispatches', {
    method: 'POST',
    body: JSON.stringify(values),
  })
}

export function fetchExecutionCheck(id: number, person: string) {
  const query = new URLSearchParams({ person })
  return json<Record<string, any>>(`/dispatches/${id}/execution-check?${query}`)
}

export function supplementReceipt(id: number, person: string) {
  return json<Record<string, any>>(`/receipts/${id}/supplement`, {
    method: 'POST',
    body: JSON.stringify({ 补传人: person }),
  })
}

export function requestResume(id: number, person: string) {
  return json<Record<string, any>>(`/dispatches/${id}/requests/resume`, {
    method: 'POST',
    body: JSON.stringify({ 申请人: person }),
  })
}

export function requestTakeover(id: number, person: string) {
  return json<Record<string, any>>(`/dispatches/${id}/requests/takeover`, {
    method: 'POST',
    body: JSON.stringify({ 申请人: person }),
  })
}

export function fetchConflicts() {
  return json<{ conflicts: Record<string, any>[]; count: number }>('/conflicts')
}

export function resolveConflict(id: number) {
  return json<Record<string, any>>(`/dispatches/${id}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ 裁决: '按厅分工' }),
  })
}

export function createResult(values: Record<string, unknown>) {
  return json<Record<string, any>>('/results', {
    method: 'POST',
    body: JSON.stringify(values),
  })
}

export function fetchPestWorkbench(round?: string) {
  const suffix = round ? `?round=${encodeURIComponent(round)}` : ''
  return json<Record<string, any>>(`/pest-workbench${suffix}`)
}

export function claimRound(person: string, round?: string) {
  return json<Record<string, any>>('/pest-claims', {
    method: 'POST',
    body: JSON.stringify({ 人员: person, 轮次: round ?? '' }),
  })
}

export function fetchAudit(dispatchId?: number) {
  const suffix = dispatchId ? `?dispatch_id=${dispatchId}` : ''
  return json<{ items: Record<string, any>[]; total: number }>(`/audit${suffix}`)
}
