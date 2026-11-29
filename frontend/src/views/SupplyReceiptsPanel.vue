<template>
  <section class="panel" data-testid="supply-receipts-panel">
    <header class="panel-head">
      <h3>备件签收</h3>
      <p class="page-desc">
        仓管对已审批的物资申请导入签收单，回传实发件数与签收批次；更正导入按批次冲正旧记录，有效实发以最新回执为准。
      </p>
    </header>

    <form class="filter-bar" data-testid="receipt-import-form" @submit.prevent="submitImport">
      <label class="filter-item">
        <span>物资申请编号</span>
        <select v-model="importForm.申请编号" data-testid="import-申请编号" required @change="syncSpec">
          <option value="" disabled>选择已审批申请</option>
          <option v-for="item in approvedSupplies" :key="item.id" :value="String(item.登记编号)">
            {{ item.登记编号 }}（{{ item.物资名称 }}，申请 {{ item.申请数量 }} 件）
          </option>
        </select>
      </label>
      <label class="filter-item">
        <span>规格型号</span>
        <input v-model="importForm.规格型号" data-testid="import-规格型号" placeholder="须与申请一致" required />
      </label>
      <label class="filter-item">
        <span>签收批次</span>
        <input v-model="importForm.签收批次" data-testid="import-签收批次" placeholder="如 BATCH-01" required />
      </label>
      <label class="filter-item">
        <span>实发件数</span>
        <input v-model="importForm.实发数量" data-testid="import-实发数量" type="number" min="1" required />
      </label>
      <label class="filter-item">
        <span>签收单附件</span>
        <input v-model="importForm.附件名称" data-testid="import-附件名称" placeholder="原文件名称" />
      </label>
      <label class="filter-item">
        <span>记录类型</span>
        <select v-model="importForm.记录类型" data-testid="import-记录类型">
          <option value="原始">原始导入</option>
          <option value="更正">更正导入</option>
        </select>
      </label>
      <button class="btn primary" data-testid="import-submit" type="submit" :disabled="importing">
        {{ importing ? '导入中…' : '导入签收单' }}
      </button>
    </form>
    <p v-if="importMessage" class="panel-message" data-testid="import-message">{{ importMessage }}</p>

    <h4 class="panel-subhead">签收记录（原文件与补录记录都可按回执查到）</h4>
    <form class="filter-bar" @submit.prevent="reloadReceipts">
      <label class="filter-item">
        <span>申请编号</span>
        <input v-model="receiptFilters.申请编号" data-testid="receipt-filter-申请编号" placeholder="按申请编号检索" />
      </label>
      <label class="filter-item">
        <span>签收批次</span>
        <input v-model="receiptFilters.签收批次" data-testid="receipt-filter-签收批次" placeholder="按批次检索" />
      </label>
      <label class="filter-item">
        <span>回执编号</span>
        <input v-model="receiptFilters.回执编号" data-testid="receipt-filter-回执编号" placeholder="按实际回执检索" />
      </label>
      <button class="btn" data-testid="receipt-query" type="submit">查询</button>
      <button class="btn ghost" type="button" @click="resetReceiptFilters">重置条件</button>
    </form>
    <table class="data-table" data-testid="receipt-table">
      <thead>
        <tr>
          <th>回执编号</th><th>申请编号</th><th>签收批次</th><th>实发件数</th>
          <th>已核销</th><th>记录类型</th><th>状态</th><th>附件</th><th>导入时间</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in receipts" :key="row.id" :data-testid="`receipt-${row.回执编号}`" :data-status="row.状态">
          <td>{{ row.回执编号 }}</td>
          <td>{{ row.申请编号 }}</td>
          <td>{{ row.签收批次 }}</td>
          <td>{{ row.实发数量 }}</td>
          <td>{{ row.已核销数量 }}</td>
          <td>{{ row.记录类型 }}</td>
          <td>{{ row.状态 }}</td>
          <td>{{ row.附件名称 }}</td>
          <td>{{ row.导入时间 }}</td>
        </tr>
        <tr v-if="!receipts.length">
          <td colspan="9" class="empty-state">暂无签收记录，请先导入签收单</td>
        </tr>
      </tbody>
    </table>

    <h4 class="panel-subhead">复检备件签收依据</h4>
    <table class="data-table" data-testid="receipt-basis-table">
      <thead>
        <tr>
          <th>申请编号</th><th>物资名称</th><th>申请数量</th><th>有效实发</th>
          <th>已核销</th><th>可用备件</th><th>批次明细</th>
        </tr>
      </thead>
      <tbody>
        <template v-for="row in basis" :key="row.supply_id">
          <tr :data-testid="`basis-${row.申请编号}`">
            <td>{{ row.申请编号 }}</td>
            <td>{{ row.物资名称 }}</td>
            <td>{{ row.申请数量 }}</td>
            <td>{{ row.有效实发 }}</td>
            <td>{{ row.已核销 }}</td>
            <td>{{ row.可用数量 }}</td>
            <td>
              <span v-for="batch in row.批次" :key="batch.签收批次" class="batch-tag">
                {{ batch.签收批次 }}：{{ batch.有效回执 }} 实发 {{ batch.有效实发 }} / 核销 {{ batch.已核销 }}
              </span>
            </td>
          </tr>
        </template>
        <tr v-if="!basis.length">
          <td colspan="7" class="empty-state">暂无签收依据</td>
        </tr>
      </tbody>
    </table>

    <h4 class="panel-subhead">物资待处理清单</h4>
    <table class="data-table" data-testid="pending-list-table">
      <thead>
        <tr>
          <th>申请编号</th><th>物资名称</th><th>申请数量</th><th>有效实发</th>
          <th>已核销</th><th>可用</th><th>待发缺口</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in pendingList.applications" :key="row.supply_id" :data-testid="`pending-${row.申请编号}`">
          <td>{{ row.申请编号 }}</td>
          <td>{{ row.物资名称 }}</td>
          <td>{{ row.申请数量 }}</td>
          <td>{{ row.有效实发 }}</td>
          <td>{{ row.已核销 }}</td>
          <td>{{ row.可用数量 }}</td>
          <td>{{ row.待发缺口 }}</td>
        </tr>
        <tr v-if="!pendingList.applications.length">
          <td colspan="7" class="empty-state">暂无已审批申请</td>
        </tr>
      </tbody>
    </table>
    <p v-if="pendingList.pending_reinspections.length" class="panel-message" data-testid="pending-reinspections">
      待补齐复检：
      <span v-for="item in pendingList.pending_reinspections" :key="item.id" class="batch-tag">
        {{ item.复检编号 }}（{{ item.设备名称 }}，需求 {{ item.需求数量 }} 件）
      </span>
    </p>
    <p v-if="pendingList.writeoffs.length" class="panel-message">
      已核销 {{ pendingList.writeoffs.length }} 笔：
      <span v-for="(item, index) in pendingList.writeoffs" :key="index" class="batch-tag">
        {{ item.复检编号 }} 核销 {{ item.回执编号 }} {{ item.核销数量 }} 件
      </span>
    </p>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  importReceipt,
  listReceipts,
  loadReceiptBasis,
  loadSupplyPendingList,
} from '@/api/backend-service'
import type { EntryRow, ReceiptBasisRow, ReceiptRow, SupplyPendingList } from '@/data/types'

const props = defineProps<{ rows: EntryRow[] }>()
const emit = defineEmits<{ changed: [] }>()

const approvedSupplies = computed(() =>
  props.rows.filter((row) => row.status === '已确认'),
)

const importForm = ref({
  申请编号: '',
  规格型号: '',
  签收批次: '',
  实发数量: '1',
  附件名称: '',
  记录类型: '原始',
})
const importing = ref(false)
const importMessage = ref('')
const errorMessage = ref('')

const receipts = ref<ReceiptRow[]>([])
const basis = ref<ReceiptBasisRow[]>([])
const pendingList = ref<SupplyPendingList>({
  applications: [],
  pending_reinspections: [],
  writeoffs: [],
  pending_count: 0,
  shortage_total: 0,
})
const receiptFilters = ref<Record<string, string>>({})

function syncSpec() {
  const supply = approvedSupplies.value.find(
    (row) => String(row.登记编号) === importForm.value.申请编号,
  )
  if (supply) importForm.value.规格型号 = String(supply.规格型号 ?? '')
}

async function submitImport() {
  importing.value = true
  importMessage.value = ''
  errorMessage.value = ''
  try {
    const result = await importReceipt({
      ...importForm.value,
      实发数量: Number(importForm.value.实发数量),
    })
    importMessage.value = result.message
    if (!result.ok) return
    importForm.value.签收批次 = ''
    importForm.value.附件名称 = ''
    importForm.value.记录类型 = '原始'
    await reloadAll()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签收单导入失败'
  } finally {
    importing.value = false
  }
}

async function reloadReceipts() {
  const filters = Object.fromEntries(
    Object.entries(receiptFilters.value).filter(([, value]) => value.trim()),
  )
  const payload = await listReceipts(filters)
  receipts.value = payload.items
}

function resetReceiptFilters() {
  receiptFilters.value = {}
  void reloadReceipts()
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    const [, basisPayload, pendingPayload] = await Promise.all([
      reloadReceipts(),
      loadReceiptBasis(),
      loadSupplyPendingList(),
    ])
    basis.value = basisPayload.items
    pendingList.value = pendingPayload
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签收数据读取失败'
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
.batch-tag {
  display: inline-block; margin: 2px 4px 2px 0; padding: 2px 8px;
  background: #eef2ff; border-radius: 10px; font-size: 12px;
}
.filter-item select {
  padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px;
}
.filter-item input {
  padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px;
}
</style>
