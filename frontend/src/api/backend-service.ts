import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  OverviewResult,
  PageResult,
  ReceiptBasisRow,
  ReceiptImportResult,
  ReceiptRow,
  ReinspectionBasis,
  ReinspectionResult,
  ReinspectionRow,
  SupplyPendingList,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---- 备件签收与设备复检（物资供应 → 备件签收 → 设备检测） ----

export async function importReceipt(
  values: Record<string, string | number>,
): Promise<ReceiptImportResult> {
  const response = await request('/api/cross/supply-receipts/import', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function listReceipts(
  filters: Record<string, string> = {},
): Promise<{ items: ReceiptRow[]; total: number }> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/cross/supply-receipts?${query}`)
  if (!response.ok) throw new Error('签收记录读取失败')
  return await response.json()
}

export async function loadReceiptBasis(
  supplyId?: number,
): Promise<{ items: ReceiptBasisRow[]; total: number }> {
  const query = supplyId ? `?supply_id=${supplyId}` : ''
  const response = await request(`/api/cross/supply-receipts/basis${query}`)
  if (!response.ok) throw new Error('签收依据读取失败')
  return await response.json()
}

export async function loadSupplyPendingList(): Promise<SupplyPendingList> {
  const response = await request('/api/cross/supply-pending-list')
  if (!response.ok) throw new Error('物资待处理清单读取失败')
  return await response.json()
}

export async function submitReinspection(values: {
  equip_inspect_id: number
  supply_id: number
  需求数量: number
}): Promise<ReinspectionResult> {
  const response = await request('/api/cross/equip-reinspect', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function listReinspections(
  equipInspectId?: number,
): Promise<{ items: ReinspectionRow[]; total: number }> {
  const query = equipInspectId ? `?equip_inspect_id=${equipInspectId}` : ''
  const response = await request(`/api/cross/equip-reinspect${query}`)
  if (!response.ok) throw new Error('复检记录读取失败')
  return await response.json()
}

export async function resumeReinspection(id: number): Promise<ReinspectionResult> {
  const response = await request(`/api/cross/equip-reinspect/${id}/resume`, {
    method: 'POST',
  })
  return await response.json()
}

export async function loadReinspectionBasis(id: number): Promise<ReinspectionBasis> {
  const response = await request(`/api/cross/equip-reinspect/${id}/basis`)
  if (!response.ok) throw new Error('签收依据回查失败')
  return await response.json()
}
