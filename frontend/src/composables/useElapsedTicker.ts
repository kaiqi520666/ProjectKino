import { onBeforeUnmount, ref, toValue, watch, type MaybeRefOrGetter, type Ref } from 'vue'

/**
 * 在活跃态期间按固定间隔更新当前时间戳（默认 1 秒），用于任务耗时显示；
 * 停止或组件卸载时自动清理定时器。
 */
export function useElapsedTicker(active: MaybeRefOrGetter<boolean>, intervalMs = 1000): Ref<number> {
  const nowTick = ref(Date.now())
  let timer: ReturnType<typeof setInterval> | null = null

  function stop() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }

  watch(
    () => Boolean(toValue(active)),
    (running) => {
      if (running) {
        nowTick.value = Date.now()
        if (timer === null) {
          timer = setInterval(() => {
            nowTick.value = Date.now()
          }, intervalMs)
        }
      } else {
        stop()
      }
    },
    { immediate: true },
  )

  onBeforeUnmount(stop)

  return nowTick
}
