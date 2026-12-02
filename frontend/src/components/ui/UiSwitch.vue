<script setup lang="ts">
import { useId } from 'vue'
import { SwitchRoot, SwitchThumb } from 'reka-ui'

defineProps<{ label: string; description?: string; disabled?: boolean }>()
const model = defineModel<boolean>({ default: false })
const id = useId()
</script>

<template>
  <div class="ui-switch-field">
    <div class="ui-switch-copy">
      <label :for="id">{{ label }}</label>
      <small v-if="description" :id="`${id}-description`">{{ description }}</small>
    </div>
    <SwitchRoot :id="id" v-model="model" class="ui-switch" :disabled="disabled" :aria-describedby="description ? `${id}-description` : undefined">
      <SwitchThumb class="ui-switch-thumb" />
    </SwitchRoot>
  </div>
</template>
