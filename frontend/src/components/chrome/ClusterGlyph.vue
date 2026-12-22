<script setup lang="ts">
/**
 * The glyph of a cluster: the first letter of its name on a tile ("Clean 15px", operator ruling
 * 2026-12-10, issue 1347). The cluster switcher, its menu and the cluster cards of All clusters use
 * it. 28px and `--r-sm` fall on whole screen pixels at 1x, 1.25x, 1.5x and 2x. The tile has its own
 * layer, so the browser smooths the white letter in gray: with subpixel smoothing, the letter had
 * red and blue edges that looked pixelated at 1x to 1.5x.
 *
 * With `id` (the `cluster_id`), the tile takes the tone of the cluster (issue 1409, option A3), so
 * the same cluster has the same color on each screen. Without it, the tile is slate. `small` is
 * the 24px tile of a menu row and of the cluster switch of a dashboard.
 */
import { computed } from 'vue'

import { clusterToneClass } from '@/lib/clusterColor'

const props = defineProps<{ name: string; id?: string; small?: boolean }>()
const letter = computed(() => (props.name[0] ?? '?').toUpperCase())
const tone = computed(() => (props.id ? clusterToneClass(props.id) : null))
</script>

<template>
  <span class="cluster-glyph" :class="[tone, { 'cluster-glyph--sm': small }]" aria-hidden="true">{{ letter }}</span>
</template>

<style scoped>
.cluster-glyph {
  display: grid;
  place-items: center;
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: var(--r-sm);
  background: var(--cl, var(--slate));
  color: var(--side-brand-fg);
  font-size: var(--text-glyph);
  font-weight: 700;
  will-change: transform;
}
/* the menu row keeps the thin letter and the 7px corner of its glyph before the color (operator,
   2026-12-22, issue 1409): only the 28px glyph of the bar and the cards is bold */
.cluster-glyph--sm {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  font-size: var(--text-mono-cell);
  font-weight: 600;
}
</style>
