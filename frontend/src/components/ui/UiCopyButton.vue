<script setup lang="ts">
/**
 * THE copy button: a `UiButton` that puts `text` on the clipboard and says "Copied ✓" after a copy.
 * A browser that blocks the clipboard gets the toast of `copyText`. A new `text` puts "Copy" back,
 * so the button never claims a copy of a text that it did not copy. After a copy, `label` goes, so
 * the name of the button is what it shows. The status line says "Copied" too, because a screen
 * reader does not always read a name that changes.
 */
import { ref, watch } from 'vue'

import UiButton from '@/components/ui/UiButton.vue'
import { copyText } from '@/lib/clipboard'

defineOptions({ inheritAttrs: false })
const props = defineProps<{
  text: string
  variant?: 'mini' | 'control' | 'quiet' | 'ghost' | 'primary'
  /** the name for a screen reader, when "Copy" alone does not say what the button copies */
  label?: string
}>()

const copied = ref(false)

watch(
  () => props.text,
  () => {
    copied.value = false
  },
)

async function onCopy() {
  const text = props.text
  copied.value = false // the status line empties first, so a second copy is said again
  const done = await copyText(text)
  copied.value = done && props.text === text
}
</script>

<template>
  <UiButton v-bind="$attrs" :variant="variant" :aria-label="copied ? undefined : label" @click="onCopy">{{ copied ? 'Copied ✓' : 'Copy' }}</UiButton>
  <span class="sr-only" role="status">{{ copied ? 'Copied' : '' }}</span>
</template>
