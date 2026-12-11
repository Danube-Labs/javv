<script setup lang="ts">
/**
 * A number of a numbers strip that counts to its new value (issue 1347, operator rulings of
 * 2026-12-10: 700 ms with a soft start, on each numbers strip). It counts from the value that it
 * shows, not from zero, so a change of the scanner switch does not make people wait for a number
 * that they already read. It counts up from zero when it first shows.
 *
 * Reduced motion shows the new value at once. So does a browser that cannot tell the motion
 * preference. While it counts, the moving digits are hidden from a screen reader, which reads the
 * final value only. At rest it is the plain number.
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { cssTimeMs, motionToken } from '@/composables/useStretchWidth'
import { fmt } from '@/lib/format'

const props = withDefaults(defineProps<{ value: number; suffix?: string }>(), { suffix: '' })

/** the number on the way; null when the count is at rest */
const moving = ref<number | null>(null)
let frame = 0

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? true
/** the soft start of the ruling: an ease-out cubic, quick at first and slow at the end */
const soft = (t: number) => 1 - Math.pow(1 - t, 3)

function count(from: number, to: number) {
  cancelAnimationFrame(frame)
  const ms = cssTimeMs(motionToken('--dur-count', '700ms'))
  if (from === to || ms <= 0 || reduced()) {
    moving.value = null
    return
  }
  const start = performance.now()
  moving.value = from
  const step = (now: number) => {
    // the time of a frame is the time at which the frame began, which can be earlier than the
    // start: below 0, the soft start went below the start value (-62 for one frame, issue 1365)
    const t = Math.min(1, Math.max(0, (now - start) / ms))
    moving.value = t < 1 ? Math.round(from + (to - from) * soft(t)) : null
    if (t < 1) frame = requestAnimationFrame(step)
  }
  frame = requestAnimationFrame(step)
}

onMounted(() => count(0, props.value))
watch(
  () => props.value,
  (to, from) => count(moving.value ?? from, to),
)
onBeforeUnmount(() => cancelAnimationFrame(frame))
</script>

<template>
  <span class="count-to">
    <template v-if="moving !== null">
      <span aria-hidden="true">{{ fmt(moving) }}{{ suffix }}</span>
      <span class="count-to-final">{{ fmt(value) }}{{ suffix }}</span>
    </template>
    <template v-else>{{ fmt(value) }}{{ suffix }}</template>
  </span>
</template>

<style scoped>
.count-to {
  font-variant-numeric: tabular-nums;
}
/* the final value for a screen reader while the digits move: out of sight, not out of the tree */
.count-to-final {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
</style>
