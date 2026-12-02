<script setup lang="ts">
import { ref, watch } from 'vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import {
  listAdminRedeemCodeUses,
  type AdminRedeemCodeItem,
  type AdminRedeemCodeUseItem,
} from '@/features/admin/api'
import { extractErrorMessage, formatCredits, formatDateTime } from '@/features/admin/format'
import { useUiStore } from '@/stores/ui'

const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  item: AdminRedeemCodeItem | null
}>()

const ui = useUiStore()
const loading = ref(false)
const usesList = ref<AdminRedeemCodeUseItem[]>([])

const usesColumns: DataTableColumn[] = [
  { key: 'email', label: '用户邮箱' },
  { key: 'nickname', label: '昵称', width: '140px' },
  { key: 'credits', label: '到账积分', align: 'right', width: '110px' },
  { key: 'createdAt', label: '兑换时间', width: '164px' },
]

watch(
  () => [open.value, props.item?.id] as const,
  async ([isOpen, codeId]) => {
    if (!isOpen || !codeId) return
    usesList.value = []
    loading.value = true
    try {
      const res = await listAdminRedeemCodeUses(codeId)
      usesList.value = res.items
    } catch (err) {
      ui.notify(extractErrorMessage(err, '加载核销记录失败'), 'error')
    } finally {
      loading.value = false
    }
  },
)
</script>

<template>
  <UiDialog
    v-model:open="open"
    :title="item ? `核销记录 · ${item.code}` : '核销记录'"
    size="wide"
  >
    <UiDataTable
      :columns="usesColumns"
      :rows="usesList"
      row-key="id"
      :loading="loading"
      empty-text="暂无核销记录"
    >
      <template #cell-credits="{ row }">
        <strong class="admin-mono is-gold">+{{ formatCredits(row.credits) }}</strong>
      </template>
      <template #cell-createdAt="{ row }">
        <span class="admin-mono admin-muted">{{ formatDateTime(row.createdAt) }}</span>
      </template>
    </UiDataTable>
  </UiDialog>
</template>

<style scoped>
.is-gold { color: var(--color-gold-soft); }
.admin-muted { color: var(--color-muted); }
</style>
