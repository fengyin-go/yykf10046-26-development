/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 人工接管：不可归类凭据。 */
export type TakeoverVoucher = EntryRow & {
  登记编号: string
  案例编号: string
  原文文本: string
  失败原因: string
  回包状态: string
  模型版本: string
  推理尝试号: string
  原始回执编号: string
  待办状态: string
  领取人: string
  领取时间: string
  决定类别: string
  决定来源: string
  决定人员: string
  决定时间: string
  未采纳材料: string
  受理证据: string
  反馈登记编号: string
  交回时间: string
}

/** 人工接管：模型回执（含迟到回包）。 */
export type ModelReceiptRow = EntryRow & {
  回执编号: string
  案例编号: string
  推理尝试号: string
  模型版本: string
  回包状态: string
  候选类别: string
  是否采纳: string
  所属凭据编号: string
  原始回执: string
  到达时间: string
}

export type TraceData = {
  voucher: TakeoverVoucher
  receipts: ModelReceiptRow[]
  feedback: EntryRow | null
  effective_decision: { 类别: string; 来源: string; 时间: string } | null
}

export type TakeoverResult<T = Record<string, unknown>> = {
  ok: boolean
  message: string
  data: T
}
