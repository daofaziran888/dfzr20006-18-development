<template>
  <section class="panel" data-testid="equip-reinspect-panel">
    <header class="panel-head">
      <h3>设备复检</h3>
      <p class="page-desc">
        值班员在设备旁提交复检，办理时核销复检备件签收依据；可用不足时登记为待补齐，物资补齐后可继续。
      </p>
    </header>

    <form class="filter-bar" data-testid="reinspect-form" @submit.prevent="submitReinspect">
      <label class="filter-item">
        <span>检测记录</span>
        <select v-model="reinspectForm.equip_inspect_id" data-testid="reinspect-equip" required>
          <option value="" disabled>选择设备</option>
          <option v-for="row in rows" :key="row.id" :value="String(row.id)">
            {{ row.登记编号 }}（{{ row.设备名称 }}）
          </option>
        </select>
      </label>
      <label class="filter-item">
        <span>物资申请</span>
        <select v-model="reinspectForm.supply_id" data-testid="reinspect-supply" required>
          <option value="" disabled>选择已审批申请</option>
          <option v-for="item in supplyOptions" :key="item.supply_id" :value="String(item.supply_id)">
            {{ item.申请编号 }}（{{ item.物资名称 }}，可用 {{ item.可用数量 }} 件）
          </option>
        </select>
      </label>
      <label class="filter-item">
        <span>需求件数</span>
        <input v-model="reinspectForm.需求数量" data-testid="reinspect-qty" type="number" min="1" required />
      </label>
      <button class="btn primary" data-testid="reinspect-submit" type="submit" :disabled="submitting">
        {{ submitting ? '提交中…' : '提交复检' }}
      </button>
    </form>
    <p v-if="reinspectMessage" class="panel-message" data-testid="reinspect-message">{{ reinspectMessage }}</p>

    <h4 class="panel-subhead">复检记录</h4>
    <table class="data-table" data-testid="reinspect-table">
      <thead>
        <tr>
          <th>复检编号</th><th>设备名称</th><th>申请编号</th><th>需求件数</th>
          <th>已核销</th><th>状态</th><th>提交时间</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in reinspections" :key="row.id" :data-testid="`reinspect-${row.复检编号}`" :data-status="row.状态">
          <td>{{ row.复检编号 }}</td>
          <td>{{ row.设备名称 }}</td>
          <td>{{ row.申请编号 }}</td>
          <td>{{ row.需求数量 }}</td>
          <td>{{ row.已核销数量 }}</td>
          <td>{{ row.状态 }}</td>
          <td>{{ row.提交时间 }}</td>
          <td class="row-actions">
            <button
              v-if="row.状态 === '待补齐'"
              class="link"
              type="button"
              :data-testid="`resume-${row.复检编号}`"
              @click="resume(row)"
            >继续</button>
            <button
              v-if="row.核销明细.length"
              class="link"
              type="button"
              :data-testid="`basis-${row.复检编号}`"
              @click="showBasis(row)"
            >签收依据</button>
          </td>
        </tr>
        <tr v-if="!reinspections.length">
          <td colspan="8" class="empty-state">暂无复检记录</td>
        </tr>
      </tbody>
    </table>

    <div v-if="basisDetail" class="modal-backdrop" data-testid="basis-modal">
      <div class="modal">
        <h3>复检 {{ basisDetail.reinspection.复检编号 }} 的签收依据</h3>
        <table class="data-table">
          <thead>
            <tr>
              <th>回执编号</th><th>签收批次</th><th>本次核销</th><th>实发件数</th>
              <th>记录类型</th><th>状态</th><th>附件</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="receipt in basisDetail.receipts" :key="receipt.id">
              <td>{{ receipt.回执编号 }}</td>
              <td>{{ receipt.签收批次 }}</td>
              <td>{{ receipt.本次核销数量 }}</td>
              <td>{{ receipt.实发数量 }}</td>
              <td>{{ receipt.记录类型 }}</td>
              <td>{{ receipt.状态 }}</td>
              <td>{{ receipt.附件名称 }}</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="basis-close" @click="basisDetail = null">关闭</button>
        </div>
      </div>
    </div>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  listEntries,
  listReinspections,
  loadReceiptBasis,
  loadReinspectionBasis,
  resumeReinspection,
  submitReinspection,
} from '@/api/backend-service'
import type {
  EntryRow,
  ReceiptBasisRow,
  ReinspectionBasis,
  ReinspectionRow,
} from '@/data/types'

const props = defineProps<{ rows: EntryRow[] }>()
const emit = defineEmits<{ changed: [] }>()

const reinspectForm = ref({ equip_inspect_id: '', supply_id: '', 需求数量: '1' })
const submitting = ref(false)
const reinspectMessage = ref('')
const errorMessage = ref('')
const reinspections = ref<ReinspectionRow[]>([])
const supplyOptions = ref<ReceiptBasisRow[]>([])
const basisDetail = ref<ReinspectionBasis | null>(null)

async function submitReinspect() {
  submitting.value = true
  reinspectMessage.value = ''
  errorMessage.value = ''
  try {
    const result = await submitReinspection({
      equip_inspect_id: Number(reinspectForm.value.equip_inspect_id),
      supply_id: Number(reinspectForm.value.supply_id),
      需求数量: Number(reinspectForm.value.需求数量),
    })
    reinspectMessage.value = result.message
    await reloadAll()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复检提交失败'
  } finally {
    submitting.value = false
  }
}

async function resume(row: ReinspectionRow) {
  errorMessage.value = ''
  try {
    const result = await resumeReinspection(row.id)
    reinspectMessage.value = result.message
    await reloadAll()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复检继续失败'
  }
}

async function showBasis(row: ReinspectionRow) {
  errorMessage.value = ''
  try {
    basisDetail.value = await loadReinspectionBasis(row.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签收依据回查失败'
  }
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    const [reinspectPayload, basisPayload] = await Promise.all([
      listReinspections(),
      loadReceiptBasis(),
    ])
    reinspections.value = reinspectPayload.items
    // 只有已审批且有签收依据的申请才能用于复检核销
    const approved = await listEntries('supply_chain')
    const approvedIds = new Set(
      approved.items.filter((row) => row.status === '已确认').map((row) => Number(row.id)),
    )
    supplyOptions.value = basisPayload.items.filter((item) => approvedIds.has(item.supply_id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复检数据读取失败'
  }
}

onMounted(reloadAll)

defineExpose({ reloadAll })
</script>

<style scoped>
.panel { margin-top: 20px; border-top: 2px solid var(--border); padding-top: 12px; }
.panel-head h3 { margin: 0 0 4px; }
.panel-subhead { margin: 16px 0 8px; font-size: 14px; }
.panel-message { font-size: 13px; color: var(--muted); }
.page-actions { margin-top: 12px; display: flex; justify-content: flex-end; }
.filter-item select, .filter-item input {
  padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px;
}
</style>
