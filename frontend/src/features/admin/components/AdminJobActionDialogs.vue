<script setup lang="ts">
import { reactive, ref } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import {
  refundAdminJob,
  rescueAdminJobMedia,
  type AdminJobItem,
} from '@/features/admin/api'
import {
  extractErrorMessage,
  formatCredits,
  JOB_TYPE_LABELS,
} from '@/features/admin/format'
import { useUiStore } from '@/stores/ui'

const emit = defineEmits<{
  completed: []
}>()

const ui = useUiStore()

const refundDialogOpen = ref(false)
const refundSubmitting = ref(false)
const refundJob = ref<AdminJobItem | null>(null)
const refundReason = ref('')

const rescueDialogOpen = ref(false)
const rescueSubmitting = ref(false)
const rescueJob = ref<AdminJobItem | null>(null)
const rescueForm = reactive({
  mediaUrl: '',
  note: '',
})

function openRefund(job: AdminJobItem) {
  refundJob.value = job
  refundReason.value = '人工核对上游未出片，退还冻结积分'
  refundDialogOpen.value = true
}

async function submitRefund() {
  if (!refundJob.value) return
  if (!refundReason.value.trim()) {
    ui.notify('请填写退款原因', 'error')
    return
  }
  refundSubmitting.value = true
  try {
    const res = await refundAdminJob(refundJob.value.id, refundReason.value.trim())
    ui.notify(`已退还 ${formatCredits(res.refundedAmount)} 积分并将任务标记为失败`, 'success')
    refundDialogOpen.value = false
    emit('completed')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '退款操作失败'), 'error')
  } finally {
    refundSubmitting.value = false
  }
}

function openRescue(job: AdminJobItem) {
  rescueJob.value = job
  const savedUpstream =
    job.resultPayload && typeof job.resultPayload.upstreamUrl === 'string'
      ? job.resultPayload.upstreamUrl
      : ''
  rescueForm.mediaUrl = savedUpstream
  rescueForm.note = ''
  rescueDialogOpen.value = true
}

async function submitRescue() {
  if (!rescueJob.value) return
  const url = rescueForm.mediaUrl.trim()
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    ui.notify('请输入有效的 http(s) 上游媒体直链', 'error')
    return
  }
  rescueSubmitting.value = true
  try {
    const res = await rescueAdminJobMedia(rescueJob.value.id, {
      mediaUrl: url,
      note: rescueForm.note.trim() || undefined,
    })
    ui.notify(
      res.settledReservation
        ? '已转存 OSS、回填成片并自动结算冻结积分'
        : '已转存 OSS 并回填成片',
      'success',
    )
    rescueDialogOpen.value = false
    emit('completed')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '补录成片失败'), 'error')
  } finally {
    rescueSubmitting.value = false
  }
}

defineExpose({ openRefund, openRescue })
</script>

<template>
  <UiDialog
    v-model:open="refundDialogOpen"
    title="退还冻结积分"
    :description="refundJob ? `退还 ${formatCredits(refundJob.reservationAmount)} 积分给 ${refundJob.userNickname || refundJob.userEmail}` : ''"
  >
    <div class="admin-form-stack">
      <div class="ui-field">
        <label class="ui-label">退款说明 <span class="ui-required">*</span></label>
        <input v-model="refundReason" class="ui-input" type="text" placeholder="记录核对结果" />
      </div>
    </div>
    <template #footer>
      <UiButton variant="secondary" @click="refundDialogOpen = false">取消</UiButton>
      <UiButton variant="danger" :loading="refundSubmitting" @click="submitRefund">
        {{ refundSubmitting ? '处理中...' : '确认退还积分' }}
      </UiButton>
    </template>
  </UiDialog>

  <UiDialog
    v-model:open="rescueDialogOpen"
    size="wide"
    title="补录成片"
    :description="rescueJob ? `${JOB_TYPE_LABELS[rescueJob.jobType] || rescueJob.jobType} · ${rescueJob.userNickname || rescueJob.userEmail}` : ''"
  >
    <div class="admin-form-stack">
      <div class="ui-field">
        <label class="ui-label">上游媒体链接 <span class="ui-required">*</span></label>
        <input
          v-model="rescueForm.mediaUrl"
          class="ui-input"
          type="url"
          placeholder="https://..."
        />
      </div>
      <div class="ui-field">
        <label class="ui-label">备注</label>
        <input
          v-model="rescueForm.note"
          class="ui-input"
          type="text"
          placeholder="可选"
        />
      </div>
    </div>
    <template #footer>
      <UiButton variant="secondary" @click="rescueDialogOpen = false">取消</UiButton>
      <UiButton variant="primary" :loading="rescueSubmitting" @click="submitRescue">
        {{ rescueSubmitting ? '转存并回填中...' : '转存 OSS 并完成结算' }}
      </UiButton>
    </template>
  </UiDialog>
</template>
