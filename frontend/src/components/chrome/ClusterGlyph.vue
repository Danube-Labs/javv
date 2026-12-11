<script setup lang="ts">
/**
 * The glyph of a cluster: the first letter of its name on a slate tile ("Clean 15px", operator
 * ruling 2026-12-10, issue 1347). The cluster switcher and the cluster cards of All clusters use it. 28px
 * and `--r-sm` fall on whole screen pixels at 1x, 1.25x, 1.5x and 2x. The tile has its own layer,
 * so the browser smooths the white letter in gray: with subpixel smoothing, the letter had red and
 * blue edges that looked pixelated at 1x to 1.5x. A parent may set another slate as the fill.
 */
import { computed } from 'vue'

const props = defineProps<{ name: string }>()
const letter = computed(() => (props.name[0] ?? '?').toUpperCase())
</script>

<template>
  <span class="cluster-glyph" aria-hidden="true">{{ letter }}</span>
</template>

<style scoped>
.cluster-glyph {
  display: grid;
  place-items: center;
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: var(--r-sm);
  background: var(--slate);
  color: var(--side-brand-fg);
  font-size: var(--text-glyph);
  font-weight: 700;
  will-change: transform;
}
</style>
