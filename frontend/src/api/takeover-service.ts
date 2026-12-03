import { request } from './client'
import type { ModelReceiptRow, TakeoverResult, TakeoverVoucher, TraceData } from '@/data/types'

/** 人工接管台专用接口：对应后端 /api/takeover/* 编排路由。 */

async function post<T>(path: string, payload: Record<string, unknown> = {}): Promise<TakeoverResult<T>> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return (await response.json()) as TakeoverResult<T>
}

async function get<T>(path: string): Promise<TakeoverResult<T>> {
  const response = await request(path)
  if (!response.ok) throw new Error('接管数据读取失败')
  return (await response.json()) as TakeoverResult<T>
}

export type PredictionForm = {
  case_id: string
  text: string
  mode: string | null
  force_category: string
  model_version: string
}

export function submitPrediction(form: PredictionForm) {
  return post<{ receipt: ModelReceiptRow; voucher: TakeoverVoucher | null }>(
    '/api/takeover/predictions',
    form,
  )
}

export function fetchTodos() {
  return get<{ items: TakeoverVoucher[] }>('/api/takeover/todos')
}

export function claimVoucher(id: number, owner: string) {
  return post<{ voucher: TakeoverVoucher }>(`/api/takeover/vouchers/${id}/claim`, { owner })
}

export function submitDecision(id: number, owner: string, category: string, note: string) {
  return post<{ voucher: TakeoverVoucher }>(`/api/takeover/vouchers/${id}/decision`, {
    owner,
    category,
    note,
  })
}

export function submitLateReceipt(
  id: number,
  payload: { mode: string | null; category: string; model_version: string; raw: string },
) {
  return post<{ adopted: boolean; receipt: ModelReceiptRow; voucher: TakeoverVoucher }>(
    `/api/takeover/vouchers/${id}/late-receipt`,
    payload,
  )
}

export function handback(id: number) {
  return post<{ voucher: TakeoverVoucher; feedback: Record<string, unknown>; reused: boolean }>(
    `/api/takeover/vouchers/${id}/handback`,
  )
}

export function fetchTrace(id: number) {
  return get<TraceData>(`/api/takeover/vouchers/${id}/trace`)
}

export function fetchReceiptByAttempt(attemptNo: string) {
  return get<{ receipt: ModelReceiptRow }>(
    `/api/takeover/receipts/by-attempt/${encodeURIComponent(attemptNo)}`,
  )
}
