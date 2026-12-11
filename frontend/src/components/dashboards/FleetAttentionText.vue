<script lang="ts">
/** a part of a sentence of Needs attention: a number in bold, then plain text */
export interface AttPart {
  n?: string
  t: string
}
</script>

<script setup lang="ts">
/**
 * The words of a row of Needs attention. A change of the scanner switch can change the words of a
 * row that stays. The words then fade through, as the scanner boxes do (operator ruling 2026-12-11,
 * issue 1365, gap 2 A). The watch reads the words as text, so new data with the same words does not move
 * them.
 */
import { computed, ref } from 'vue'

import { useFadeThrough } from '@/composables/useFadeThrough'

const props = defineProps<{ sentence: AttPart[] }>()

const el = ref<HTMLElement | null>(null)
const shown = useFadeThrough(
  () => JSON.stringify(props.sentence),
  () => (el.value ? [el.value] : []),
)
const parts = computed(() => JSON.parse(shown.value) as AttPart[])
</script>

<template>
  <span ref="el" class="att-text"><template v-for="(p, i) in parts" :key="i"><b v-if="p.n" class="att-n">{{ p.n }}</b>{{ p.t }}</template></span>
</template>

<style scoped>
.att-n {
  font-family: var(--font-mono);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
</style>
