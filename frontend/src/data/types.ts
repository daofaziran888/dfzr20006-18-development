/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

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

/** 备件签收单：仓管回传的实发件数与签收批次，更正会冲正同批次旧记录。 */
export type ReceiptRow = {
  id: number
  回执编号: string
  申请编号: string
  supply_id: number
  规格型号: string
  签收批次: string
  实发数量: number
  已核销数量: number
  附件名称: string
  记录类型: '原始' | '更正'
  状态: '有效' | '已冲正'
  导入时间: string
}

export type ReceiptImportResult = {
  ok: boolean
  message: string
  receipt?: ReceiptRow
  superseded?: string[]
  批次有效实发?: number
  申请可用数量?: number
}

/** 复检备件签收依据：按申请+批次汇总有效实发、已核销与可用。 */
export type ReceiptBasisRow = {
  supply_id: number
  申请编号: string
  物资名称: string
  规格型号: string
  申请数量: number
  有效实发: number
  已核销: number
  可用数量: number
  批次: {
    签收批次: string
    有效回执: string
    有效实发: number
    已核销: number
    可用: number
    记录数: number
  }[]
}

/** 复检记录：核销明细引用签收回执，便于回查签收依据。 */
export type ReinspectionRow = {
  id: number
  复检编号: string
  equip_inspect_id: number
  设备名称: string
  supply_id: number
  申请编号: string
  需求数量: number
  已核销数量: number
  状态: '已完成' | '待补齐'
  核销明细: { 回执编号: string; 签收批次: string; 数量: number }[]
  提交时间: string
  完成时间: string
}

export type ReinspectionResult = {
  ok: boolean
  message: string
  reinspection?: ReinspectionRow
}

export type ReinspectionBasis = {
  ok: boolean
  reinspection: ReinspectionRow
  receipts: (ReceiptRow & { 本次核销数量: number })[]
}

/** 物资待处理清单：发货缺口、待补齐复检与核销结果。 */
export type SupplyPendingList = {
  applications: {
    supply_id: number
    申请编号: string
    物资名称: string
    规格型号: string
    申请数量: number
    有效实发: number
    已核销: number
    可用数量: number
    待发缺口: number
  }[]
  pending_reinspections: ReinspectionRow[]
  writeoffs: {
    复检编号: string
    设备名称: string
    申请编号: string
    回执编号: string
    签收批次: string
    核销数量: number
  }[]
  pending_count: number
  shortage_total: number
}
