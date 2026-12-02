<script setup lang="ts" generic="T extends string | number = string">
import { computed, ref, useAttrs, useId, useSlots } from 'vue'
import { X } from 'lucide-vue-next'

defineOptions({ inheritAttrs: false })
const props = withDefaults(
  defineProps<{
    modelValue?: T
    modelModifiers?: { trim?: boolean; number?: boolean }
    label?: string
    hint?: string
    error?: string
    id?: string
    size?: 'sm' | 'md'
    clearable?: boolean
    required?: boolean
  }>(),
  { size: 'md', clearable: false },
)
const emit = defineEmits<{
  'update:modelValue': [value: T]
  clear: []
}>()
const inputRef = ref<HTMLInputElement | null>(null)
const attrs = useAttrs()
const slots = useSlots()
const generatedId = useId()
const fieldId = computed(() => props.id || generatedId)
const messageId = computed(() => (props.error || props.hint ? `${fieldId.value}-message` : undefined))
const showClear = computed(() => props.clearable && String(props.modelValue ?? '').length > 0 && !attrs.disabled)
const hasTrailing = computed(() => Boolean(slots.trailing) || showClear.value)

function handleInput(event: Event) {
  const raw = (event.target as HTMLInputElement).value
  if (props.modelModifiers?.number || typeof props.modelValue === 'number') {
    const parsed = raw === '' ? Number.NaN : Number(raw)
    emit('update:modelValue', (Number.isFinite(parsed) ? parsed : raw) as T)
    return
  }
  emit('update:modelValue', (props.modelModifiers?.trim ? raw.trim() : raw) as T)
}

function handleChange(event: Event) {
  if (!props.modelModifiers?.trim) return
  const target = event.target as HTMLInputElement
  const trimmed = target.value.trim()
  if (trimmed !== target.value) {
    target.value = trimmed
    emit('update:modelValue', trimmed as T)
  }
}

function handleClear() {
  emit('update:modelValue', '' as T)
  emit('clear')
}

defineExpose({
  focus: () => inputRef.value?.focus(),
  select: () => inputRef.value?.select(),
  input: inputRef,
})
</script>

<template>
  <div class="ui-field">
    <label v-if="label" :for="fieldId" class="ui-label">
      {{ label }}<span v-if="required" class="ui-required" aria-hidden="true">*</span>
    </label>
    <div
      class="ui-input-wrap"
      :class="{
        'ui-input-wrap--sm': size === 'sm',
        'has-error': error,
        'has-leading': Boolean($slots.leading),
        'has-trailing': hasTrailing,
      }"
    >
      <span v-if="$slots.leading" class="ui-input-icon" aria-hidden="true"><slot name="leading" /></span>
      <input
        :id="fieldId"
        ref="inputRef"
        :value="modelValue ?? ''"
        class="ui-input"
        :class="size === 'sm' ? 'ui-input--sm' : undefined"
        :required="required"
        :aria-invalid="error ? true : undefined"
        :aria-describedby="messageId"
        v-bind="$attrs"
        @input="handleInput"
        @change="handleChange"
      />
      <span v-if="hasTrailing" class="ui-input-trailing">
        <button
          v-if="showClear"
          type="button"
          class="ui-input-clear"
          aria-label="清空"
          @click="handleClear"
        >
          <X :size="12" aria-hidden="true" />
        </button>
        <slot name="trailing" />
      </span>
    </div>
    <p v-if="error || hint" :id="messageId" class="ui-field-message" :class="{ 'is-error': error }" :role="error ? 'alert' : undefined">
      {{ error || hint }}
    </p>
  </div>
</template>
