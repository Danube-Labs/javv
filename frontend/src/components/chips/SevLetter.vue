<script setup lang="ts">
/**
 * A severity as a small square with its first letter (issue 1347, the cluster cards, after the
 * Command Center of DefectDojo): the `-fg` and `-bg` tokens of the level (tip 9), with its line.
 * The count stands next to it in plain text. The full word is its title. Use `SevChip` where
 * the word itself must show.
 */
import { computed } from 'vue'

import { SEVERITIES, type Severity } from '@/styles/tokens'

const props = defineProps<{ level: Severity }>()

const sev = computed<Severity>(() => ((SEVERITIES as readonly string[]).includes(props.level) ? props.level : 'unknown'))
const word = computed(() => sev.value[0]!.toUpperCase() + sev.value.slice(1))
</script>

<template>
  <span class="sev-letter" :data-sev="sev" :title="word">{{ word[0] }}</span>
</template>

<style scoped>
.sev-letter {
  display: inline-grid;
  place-items: center;
  width: 16px;
  height: 16px;
  border: 1px solid;
  border-radius: 3px;
  font-family: var(--font-mono);
  font-size: var(--text-facet-label);
  font-weight: 700;
}
.sev-letter[data-sev='critical'] {
  background: var(--sev-critical-bg);
  color: var(--sev-critical-fg);
  border-color: var(--sev-critical-line);
}
.sev-letter[data-sev='high'] {
  background: var(--sev-high-bg);
  color: var(--sev-high-fg);
  border-color: var(--sev-high-line);
}
.sev-letter[data-sev='medium'] {
  background: var(--sev-medium-bg);
  color: var(--sev-medium-fg);
  border-color: var(--sev-medium-line);
}
.sev-letter[data-sev='low'] {
  background: var(--sev-low-bg);
  color: var(--sev-low-fg);
  border-color: var(--sev-low-line);
}
.sev-letter[data-sev='negligible'] {
  background: var(--sev-negligible-bg);
  color: var(--sev-negligible-fg);
  border-color: var(--sev-negligible-line);
}
.sev-letter[data-sev='unknown'] {
  background: var(--sev-unknown-bg);
  color: var(--sev-unknown-fg);
  border-color: var(--sev-unknown-line);
}
</style>
