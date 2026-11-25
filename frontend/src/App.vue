<script setup lang="ts">
import { TooltipProvider } from 'reka-ui'
import UiToastViewport from '@/components/ui/UiToastViewport.vue'
</script>

<template>
  <TooltipProvider :delay-duration="300">
    <RouterView />
    <UiToastViewport />
  </TooltipProvider>
</template>
