<script setup lang="ts">
import { onMounted, ref, useTemplateRef } from 'vue'
import {
  Cloud,
  Headphones,
  LogIn,
  RefreshCw,
  Save,
  Settings,
  ShieldCheck,
  Trash2,
  Upload,
  UserPlus,
} from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import {
  getAdminSettings,
  updateAdminCustomerServiceSettings,
  updateAdminLoginSettings,
  updateAdminOssSettings,
  updateAdminRegistrationSettings,
  updateAdminTurnstileSettings,
  uploadCustomerServiceQrToOss,
} from '@/features/admin/api'
import { extractErrorMessage } from '@/features/admin/format'
import { useSiteStore } from '@/stores/site'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()
const siteStore = useSiteStore()

const loading = ref(false)
const ossSaving = ref(false)
const regSaving = ref(false)
const turnstileSaving = ref(false)
const loginSaving = ref(false)
const csUploading = ref(false)
const csSaving = ref(false)
const qrFileInput = useTemplateRef<HTMLInputElement>('qrFileInput')

const ossMeta = ref({
  hasCredentials: false,
  configured: false,
})

const ossForm = ref({
  endpoint: '',
  bucket: '',
  publicBaseUrl: '',
  prefix: 'framedrama',
  timeoutSeconds: 30,
  accessKeyId: '',
  accessKeySecret: '',
})

const regForm = ref({
  initialCredits: '0.00',
  defaultUsageMultiplier: '1.0000',
})

const turnstileMeta = ref({
  hasSecretKey: false,
})

const turnstileForm = ref({
  enabled: false,
  siteKey: '',
  secretKey: '',
})

const loginForm = ref({
  allowConcurrentLogin: false,
})

const csForm = ref({
  qrImageKey: '',
  qrImageUrl: '',
  configured: false,
})

async function loadSettings() {
  loading.value = true
  try {
    const res = await getAdminSettings()
    ossForm.value = {
      endpoint: res.oss.endpoint,
      bucket: res.oss.bucket,
      publicBaseUrl: res.oss.publicBaseUrl,
      prefix: res.oss.prefix || 'framedrama',
      timeoutSeconds: res.oss.timeoutSeconds || 30,
      accessKeyId: '',
      accessKeySecret: '',
    }
    ossMeta.value = {
      hasCredentials: res.oss.hasCredentials,
      configured: res.oss.configured,
    }
    regForm.value = {
      initialCredits: res.registration.initialCredits,
      defaultUsageMultiplier: res.registration.defaultUsageMultiplier,
    }
    turnstileForm.value = {
      enabled: res.turnstile.enabled,
      siteKey: res.turnstile.siteKey,
      secretKey: '',
    }
    turnstileMeta.value = {
      hasSecretKey: res.turnstile.hasSecretKey,
    }
    loginForm.value = {
      allowConcurrentLogin: res.login.allowConcurrentLogin,
    }
    csForm.value = {
      qrImageKey: res.customerService.qrImageKey,
      qrImageUrl: res.customerService.qrImageUrl,
      configured: res.customerService.configured,
    }
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载系统设置失败'), 'error')
  } finally {
    loading.value = false
  }
}

async function saveOss() {
  if (!ossForm.value.endpoint.trim() || !ossForm.value.bucket.trim()) {
    ui.notify('请填写 OSS Endpoint 和 Bucket 名称', 'error')
    return
  }
  ossSaving.value = true
  try {
    const res = await updateAdminOssSettings({
      endpoint: ossForm.value.endpoint.trim(),
      bucket: ossForm.value.bucket.trim(),
      publicBaseUrl: ossForm.value.publicBaseUrl.trim(),
      prefix: ossForm.value.prefix.trim() || 'framedrama',
      timeoutSeconds: Number(ossForm.value.timeoutSeconds) || 30,
      accessKeyId: ossForm.value.accessKeyId.trim() || undefined,
      accessKeySecret: ossForm.value.accessKeySecret.trim() || undefined,
    })
    ossMeta.value = {
      hasCredentials: res.hasCredentials,
      configured: res.configured,
    }
    ossForm.value.accessKeyId = ''
    ossForm.value.accessKeySecret = ''
    ui.notify('阿里云 OSS 配置已保存', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存 OSS 配置失败'), 'error')
  } finally {
    ossSaving.value = false
  }
}

async function saveRegistration() {
  const credits = Number(regForm.value.initialCredits)
  const mult = Number(regForm.value.defaultUsageMultiplier)
  if (!Number.isFinite(credits) || credits < 0) {
    ui.notify('注册赠送积分必须大于等于 0', 'error')
    return
  }
  if (!Number.isFinite(mult) || mult <= 0 || mult > 100) {
    ui.notify('默认计费倍率必须在 0 ~ 100 之间', 'error')
    return
  }
  regSaving.value = true
  try {
    const res = await updateAdminRegistrationSettings({
      initialCredits: String(regForm.value.initialCredits).trim(),
      defaultUsageMultiplier: String(regForm.value.defaultUsageMultiplier).trim(),
    })
    regForm.value = {
      initialCredits: res.initialCredits,
      defaultUsageMultiplier: res.defaultUsageMultiplier,
    }
    ui.notify('注册配置已保存', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存注册配置失败'), 'error')
  } finally {
    regSaving.value = false
  }
}

async function saveTurnstile() {
  const cleanSiteKey = turnstileForm.value.siteKey.trim()
  const cleanSecretKey = turnstileForm.value.secretKey.trim()
  if (turnstileForm.value.enabled && (!cleanSiteKey || (!cleanSecretKey && !turnstileMeta.value.hasSecretKey))) {
    ui.notify('启用人机验证前请填写站点密钥与密钥', 'error')
    return
  }
  turnstileSaving.value = true
  try {
    const res = await updateAdminTurnstileSettings({
      enabled: turnstileForm.value.enabled,
      siteKey: cleanSiteKey,
      secretKey: cleanSecretKey || undefined,
    })
    turnstileForm.value = {
      enabled: res.enabled,
      siteKey: res.siteKey,
      secretKey: '',
    }
    turnstileMeta.value = {
      hasSecretKey: res.hasSecretKey,
    }
    ui.notify('人机验证配置已保存', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存人机验证配置失败'), 'error')
  } finally {
    turnstileSaving.value = false
  }
}

async function saveLoginSettings() {
  loginSaving.value = true
  try {
    const res = await updateAdminLoginSettings({
      allowConcurrentLogin: loginForm.value.allowConcurrentLogin,
    })
    loginForm.value.allowConcurrentLogin = res.allowConcurrentLogin
    ui.notify('登录设置已保存', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存登录设置失败'), 'error')
  } finally {
    loginSaving.value = false
  }
}

function triggerQrPick() {
  qrFileInput.value?.click()
}

async function handleQrFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const raw = input.files?.[0]
  input.value = ''
  if (!raw) return
  if (!raw.type.startsWith('image/')) {
    ui.notify('请选择图片文件', 'error')
    return
  }
  if (raw.size > 10 * 1024 * 1024) {
    ui.notify('二维码原图不能超过 10 MB', 'error')
    return
  }
  csUploading.value = true
  try {
    const uploaded = await uploadCustomerServiceQrToOss(raw)
    const saved = await updateAdminCustomerServiceSettings({
      qrImageKey: uploaded.key,
      qrImageUrl: uploaded.url,
    })
    csForm.value = {
      qrImageKey: saved.qrImageKey,
      qrImageUrl: saved.qrImageUrl,
      configured: saved.configured,
    }
    siteStore.setCustomerServiceQrUrl(saved.qrImageUrl || null)
    ui.notify('客服二维码已上传并生效', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '上传客服二维码失败'), 'error')
  } finally {
    csUploading.value = false
  }
}

async function clearCustomerServiceQr() {
  if (!csForm.value.configured || csSaving.value) return
  csSaving.value = true
  try {
    const saved = await updateAdminCustomerServiceSettings({
      qrImageKey: '',
      qrImageUrl: '',
    })
    csForm.value = {
      qrImageKey: saved.qrImageKey,
      qrImageUrl: saved.qrImageUrl,
      configured: saved.configured,
    }
    siteStore.setCustomerServiceQrUrl(null)
    ui.notify('已移除客服二维码', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '移除客服二维码失败'), 'error')
  } finally {
    csSaving.value = false
  }
}

onMounted(loadSettings)
</script>

<template>
  <section class="admin-section">
    <WorkspacePageHeader eyebrow="管理后台" title="系统与 OSS">
      <template #icon><Settings :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <UiButton variant="secondary" size="sm" :disabled="loading" @click="loadSettings">
          <template #leading><RefreshCw :size="14" :class="{ 'ui-spin': loading }" /></template>
          刷新
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <div v-if="loading && !ossForm.endpoint && !ossForm.bucket" class="admin-loading">正在加载系统配置...</div>

    <div v-else class="admin-settings-grid">
      <!-- OSS 配置 -->
      <form class="admin-card admin-form-stack" @submit.prevent="saveOss">
        <div class="admin-card-head" style="margin-bottom: 4px;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <Cloud :size="17" />
            <h3>阿里云 OSS 对象存储</h3>
          </div>
          <UiBadge :tone="ossMeta.configured ? 'success' : 'danger'">
            {{ ossMeta.configured ? '已生效' : '未配置' }}
          </UiBadge>
        </div>

        <div class="ui-field">
          <label class="ui-label">OSS Endpoint <span class="ui-required">*</span></label>
          <input
            v-model="ossForm.endpoint"
            class="ui-input admin-mono"
            type="text"
            placeholder="例如：https://oss-cn-hangzhou.aliyuncs.com"
          />
        </div>

        <div class="ui-field">
          <label class="ui-label">Bucket 名称 <span class="ui-required">*</span></label>
          <input v-model="ossForm.bucket" class="ui-input admin-mono" type="text" placeholder="例如：my-bucket" />
        </div>

        <div class="ui-field">
          <label class="ui-label">对外访问域名</label>
          <input
            v-model="ossForm.publicBaseUrl"
            class="ui-input admin-mono"
            type="text"
            placeholder="选填，如 https://cdn.example.com"
          />
        </div>

        <div class="admin-settings-grid">
          <div class="ui-field">
            <label class="ui-label">路径前缀</label>
            <input v-model="ossForm.prefix" class="ui-input admin-mono" type="text" placeholder="framedrama" />
          </div>
          <div class="ui-field">
            <label class="ui-label">超时秒数</label>
            <input v-model.number="ossForm.timeoutSeconds" class="ui-input admin-mono" type="number" min="5" max="120" />
          </div>
        </div>

        <div class="ui-field">
          <label class="ui-label">AccessKey ID</label>
          <input
            v-model="ossForm.accessKeyId"
            class="ui-input admin-mono"
            type="password"
            autocomplete="off"
            :placeholder="ossMeta.hasCredentials ? '已保存，留空不修改' : '请输入 AccessKey ID'"
          />
        </div>

        <div class="ui-field">
          <label class="ui-label">AccessKey Secret</label>
          <input
            v-model="ossForm.accessKeySecret"
            class="ui-input admin-mono"
            type="password"
            autocomplete="off"
            :placeholder="ossMeta.hasCredentials ? '已保存，留空不修改' : '请输入 AccessKey Secret'"
          />
        </div>

        <div style="display: flex; justify-content: flex-end; margin-top: 6px;">
          <UiButton type="submit" variant="primary" size="sm" :loading="ossSaving">
            <template #leading><Save :size="14" /></template>
            {{ ossSaving ? '保存中...' : '保存 OSS 配置' }}
          </UiButton>
        </div>
      </form>

      <div class="admin-settings-col">
        <!-- 人机验证配置 -->
        <form class="admin-card admin-form-stack" @submit.prevent="saveTurnstile">
          <div class="admin-card-head" style="margin-bottom: 4px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <ShieldCheck :size="17" />
              <h3>人机验证</h3>
            </div>
            <UiBadge :tone="turnstileForm.enabled ? 'success' : 'neutral'">
              {{ turnstileForm.enabled ? '已启用' : '未启用' }}
            </UiBadge>
          </div>

          <UiSwitch v-model="turnstileForm.enabled" label="启用 Turnstile" />

          <div class="ui-field">
            <label class="ui-label">站点密钥（Site Key）</label>
            <input
              v-model.trim="turnstileForm.siteKey"
              class="ui-input admin-mono"
              type="text"
              maxlength="256"
              autocomplete="off"
              placeholder="例如：0x4AAAAAAA..."
            />
          </div>

          <div class="ui-field">
            <label class="ui-label">密钥（Secret Key）</label>
            <input
              v-model.trim="turnstileForm.secretKey"
              class="ui-input admin-mono"
              type="password"
              maxlength="256"
              autocomplete="new-password"
              :placeholder="turnstileMeta.hasSecretKey ? '已配置，留空保留' : '请输入 Secret Key'"
            />
          </div>

          <p class="admin-muted" style="margin: 0; font-size: 12px;">
            启用后，登录及注册需完成人机验证。请在 Cloudflare 中允许本站域名。
          </p>

          <div style="display: flex; justify-content: flex-end; margin-top: 6px;">
            <UiButton type="submit" variant="primary" size="sm" :loading="turnstileSaving">
              <template #leading><Save :size="14" /></template>
              {{ turnstileSaving ? '保存中...' : '保存' }}
            </UiButton>
          </div>
        </form>

        <!-- 登录设置 -->
        <form class="admin-card admin-form-stack" @submit.prevent="saveLoginSettings">
          <div class="admin-card-head" style="margin-bottom: 4px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <LogIn :size="17" />
              <h3>登录设置</h3>
            </div>
            <UiBadge :tone="loginForm.allowConcurrentLogin ? 'gold' : 'neutral'">
              {{ loginForm.allowConcurrentLogin ? '允许同时登录' : '单端登录' }}
            </UiBadge>
          </div>

          <UiSwitch
            v-model="loginForm.allowConcurrentLogin"
            label="允许同时登录"
            description="关闭后，新登录将使旧登录失效。修改从下一次登录开始生效。"
          />

          <div style="display: flex; justify-content: flex-end; margin-top: 6px;">
            <UiButton type="submit" variant="primary" size="sm" :loading="loginSaving">
              <template #leading><Save :size="14" /></template>
              {{ loginSaving ? '保存中...' : '保存登录设置' }}
            </UiButton>
          </div>
        </form>

        <!-- 注册配置 -->
        <form class="admin-card admin-form-stack" @submit.prevent="saveRegistration">
          <div class="admin-card-head" style="margin-bottom: 4px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <UserPlus :size="17" />
              <h3>注册配置</h3>
            </div>
            <UiBadge tone="gold">即时生效</UiBadge>
          </div>

          <div class="ui-field">
            <label class="ui-label">注册赠送积分</label>
            <input
              v-model="regForm.initialCredits"
              class="ui-input admin-mono"
              type="number"
              step="0.01"
              min="0"
              max="1000000"
            />
          </div>

          <div class="ui-field">
            <label class="ui-label">默认消费倍率</label>
            <input
              v-model="regForm.defaultUsageMultiplier"
              class="ui-input admin-mono"
              type="number"
              step="0.0001"
              min="0.01"
              max="100"
            />
          </div>

          <div style="display: flex; justify-content: flex-end; margin-top: 6px;">
            <UiButton type="submit" variant="primary" size="sm" :loading="regSaving">
              <template #leading><Save :size="14" /></template>
              {{ regSaving ? '保存中...' : '保存注册配置' }}
            </UiButton>
          </div>
        </form>

        <!-- 联系客服二维码 -->
        <div class="admin-card admin-form-stack">
          <div class="admin-card-head" style="margin-bottom: 4px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <Headphones :size="17" />
              <h3>联系客服二维码</h3>
            </div>
            <UiBadge :tone="csForm.configured ? 'success' : 'neutral'">
              {{ csForm.configured ? '已展示' : '未配置' }}
            </UiBadge>
          </div>

          <input
            ref="qrFileInput"
            type="file"
            accept="image/*"
            style="display: none;"
            @change="handleQrFileChange"
          />

          <div v-if="csForm.qrImageUrl" class="cs-admin-preview">
            <img :src="csForm.qrImageUrl" alt="客服二维码预览" />
          </div>

          <div class="admin-actions" style="justify-content: flex-end;">
            <UiButton
              v-if="csForm.configured"
              variant="danger"
              size="sm"
              :loading="csSaving"
              :disabled="csUploading"
              @click="clearCustomerServiceQr"
            >
              <template #leading><Trash2 :size="14" /></template>
              移除
            </UiButton>
            <UiButton
              variant="primary"
              size="sm"
              :loading="csUploading"
              :disabled="csSaving"
              @click="triggerQrPick"
            >
              <template #leading><Upload :size="14" /></template>
              {{ csForm.configured ? '替换二维码' : '上传二维码' }}
            </UiButton>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.admin-settings-col {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.cs-admin-preview {
  display: flex;
  justify-content: center;
  padding: 14px;
  border-radius: 10px;
  border: 1px solid var(--border-subtle);
  background: rgb(255 255 255 / 2.5%);
}

.cs-admin-preview img {
  display: block;
  width: 180px;
  max-width: 100%;
  height: auto;
  border-radius: 8px;
  background: #fff;
  object-fit: contain;
}
</style>
