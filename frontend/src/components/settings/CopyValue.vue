<script setup lang="ts">
/**
 * A value to copy, in the mono box of a token (SCREENS §13.5, §13.9): a token shown one time, or
 * the URL of the MCP endpoint. With `copy`, a Copy button sits beside the box and says "Copied"
 * after a copy. A browser that blocks the clipboard gets a toast, and the text stays selectable.
 * `primary` is for the window whose job is the copy (issue 1127, D3 G): the button is the main
 * action, as tall as the box.
 */
import UiCopyButton from '@/components/ui/UiCopyButton.vue'

defineProps<{ value: string; copy?: string; primary?: boolean }>()
</script>

<template>
  <div class="copy-value" :class="{ 'copy-value--primary': primary }">
    <div class="copy-box mono-cell sm" :class="{ 'copy-box--row': copy && !primary }">{{ value }}</div>
    <UiCopyButton v-if="copy" :text="value" :variant="primary ? 'primary' : undefined" :label="copy" />
  </div>
</template>

<style scoped>
.copy-value {
  display: flex;
  align-items: center;
  gap: 10px;
}
.copy-box {
  flex: 1;
  min-width: 0;
  padding: 12px 14px;
  background: var(--panel);
  border: 1px solid var(--line2);
  border-radius: var(--r-sm);
  word-break: break-all;
  user-select: all;
}
/* the primary button stands as tall as the box beside it */
.copy-value--primary {
  align-items: stretch;
}
/* beside its Copy button, the box takes the height of a settings value (Cluster's ingest endpoint) */
.copy-box--row {
  padding: 8px 11px;
}
</style>
