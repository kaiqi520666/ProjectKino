<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import { updateAdminProvider, type AdminProvider } from '@/features/admin/api'
import { extractErrorMessage } from '@/lib/format'
import { useUiStore } from '@/stores/ui'

const props = defineProps<{
  provider: AdminProvider | null
}>()

const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{
  saved: []
}>()

const ui = useUiStore()
const submitting = ref(false)

const enabledOptions = [
  { value: 'true', label: '启用' },
  { value: 'false', label: '停用' },
]

const form = reactive({
  displayName: '',
  baseUrl: '',
  apiKey: '',
  enabled: 'true',
})

watch(
  () => [open.value, props.provider] as const,
  ([isOpen, target]) => {
    if (!isOpen || !target) return
    form.displayName = target.displayName
    form.baseUrl = target.baseUrl
    form.apiKey = ''
    form.enabled = target.enabled ? 'true' : 'false'
  },
)

async function submit() {
  if (!props.provider) return
  if (!form.displayName.trim() || !form.baseUrl.trim()) {
    ui.notify('供应商名称和接口地址不能为空', 'error')
    return
  }
  submitting.value = true
  try {
    await updateAdminProvider(props.provider.key, {
      displayName: form.displayName.trim(),
      baseUrl: form.baseUrl.trim(),
      apiKey: form.apiKey.trim() || undefined,
      enabled: form.enabled === 'true',
    })
    ui.notify(`已更新供应商 ${props.provider.displayName}`, 'success')
    open.value = false
    emit('saved')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存供应商失败'), 'error')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <UiDialog
    v-model:open="open"
    title="编辑供应商"
    :description="provider ? `${provider.key} · ${provider.adapter}` : ''"
  >
    <div class="admin-form-stack">
      <UiInput v-model="form.displayName" label="名称" type="text" required />
      <UiInput v-model="form.baseUrl" class="admin-mono" label="接口地址" type="url" required />
      <UiInput
        v-model="form.apiKey"
        class="admin-mono"
        label="API Key"
        type="password"
        autocomplete="off"
        :placeholder="provider?.hasApiKey ? '已配置，留空不修改' : '请输入 API Key'"
      />
      <UiSelect v-model="form.enabled" label="启用状态" :options="enabledOptions" />
    </div>
    <template #footer>
      <UiButton variant="secondary" @click="open = false">取消</UiButton>
      <UiButton variant="primary" :loading="submitting" @click="submit">
        {{ submitting ? '保存中...' : '保存' }}
      </UiButton>
    </template>
  </UiDialog>
</template>
