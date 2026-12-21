<script setup lang="ts">
/** The prototype's cluster switcher: glyph + name + mono cluster_id, dropdown per cluster_id. The
 * dot before the name gives the state of the selected cluster (issue 1347, `clusterDot`). */
import { computed } from 'vue'

import ClusterGlyph from '@/components/chrome/ClusterGlyph.vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import UiDropdown from '@/components/ui/UiDropdown.vue'
import { useNow } from '@/composables/useNow'
import { useClusterStore } from '@/stores/cluster'
import { useFreshnessStore } from '@/stores/freshness'
import { useStalenessStore } from '@/stores/staleness'
import { clusterDot } from '@/system/clusterDot'
import { RETIREMENT_TICK_MS, retirementStatus } from '@/system/retirement'

const clusterStore = useClusterStore()
const freshness = useFreshnessStore()
const staleness = useStalenessStore()

const selected = computed(() => clusterStore.selected)
// the clock of the retirement line, so the dot turns amber with it and not only at a list refresh
const now = useNow(RETIREMENT_TICK_MS)
const dot = computed(() =>
  selected.value
    ? clusterDot(retirementStatus(selected.value, now.value), freshness.check, staleness.bannerThresholdS)
    : 'none',
)
const glyph = (name: string) => (name[0] ?? '?').toUpperCase()
</script>

<template>
  <UiDropdown v-if="selected" class="cluster-dd">
    <template #trigger="{ toggle, open }">
      <button class="cluster-btn bar-control press" @click="toggle">
        <ClusterGlyph :name="selected.cluster_name" />
        <span class="info">
          <span class="name"><i class="cl-dot" :class="`cl-dot--${dot}`" aria-hidden="true" />{{ selected.cluster_name }}</span>
          <span class="id mono">{{ selected.cluster_id }}</span>
        </span>
        <AppIcon name="chevron" :size="14" class="chev" :class="{ open }" />
      </button>
    </template>
    <template #default="{ close }">
      <div class="menu">
        <div class="head">Clusters · by ID</div>
        <button
          v-for="c in clusterStore.clusters"
          :key="c.cluster_id"
          class="item"
          :class="{ on: c.cluster_id === clusterStore.selectedId }"
          @click="clusterStore.select(c.cluster_id); close()"
        >
          <span class="glyph sm">{{ glyph(c.cluster_name) }}</span>
          <span class="info">
            <span class="name">{{ c.cluster_name }}</span>
            <span class="id mono">{{ c.cluster_id }}</span>
          </span>
        </button>
      </div>
    </template>
  </UiDropdown>
</template>

<style scoped>
/* the switcher gives way first at the 1024 floor (its name and id truncate), so the time picker
   keeps one line (issue 647) and the bell and the avatar stay in the bar (issue 1347) */
.cluster-dd {
  flex: 0 1 260px;
  min-width: 0;
}
/* the look of a bar control is the .bar-control skin of base.css (issue 1347) */
.cluster-btn {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 10px;
  max-width: 320px;
}
.cluster-btn .name {
  color: var(--side-brand-fg);
}
.cluster-btn .id,
.cluster-btn .chev {
  color: var(--side-fg);
}
/* the dim text fades with the fill of the skin; the chevron keeps its turn */
.cluster-btn .id {
  transition: color var(--dur-quick) var(--ease-out);
}
.cluster-btn .chev {
  transition:
    color var(--dur-quick) var(--ease-out),
    transform var(--dur-quick) var(--ease-out);
}
@media (prefers-reduced-motion: reduce) {
  .cluster-btn .id,
  .cluster-btn .chev {
    transition: none;
  }
}
/* AA on the hover fill too (operator ruling Q1 B, 2026-12-10): --side-label was 3.33:1 at rest */
.cluster-btn:hover .id,
.cluster-btn:hover .chev {
  color: var(--side-fg-hover);
}
.cluster-btn .cluster-glyph {
  background: var(--slate2);
}
/* the state dot of the selected cluster: 6px, inline before its name ("Inline", operator ruling
   2026-12-10). The banners under the bar say the same state in words */
.cl-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 6px;
  border-radius: 50%;
  vertical-align: 2px;
  background: var(--health-none-dot);
}
.cl-dot--ok {
  background: var(--health-ok-dot);
}
.cl-dot--silent {
  background: var(--bar-dot-down);
}
.cl-dot--retiring {
  background: var(--bar-dot-degraded);
}
.glyph {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: var(--slate);
  color: var(--side-brand-fg);
  display: grid;
  place-items: center;
  font-weight: 600;
  font-size: var(--text-body);
  flex: none;
}
.glyph.sm {
  width: 24px;
  height: 24px;
  font-size: var(--text-mono-cell);
}
.info {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
  text-align: left;
  min-width: 0;
}
.name {
  font-size: var(--text-body);
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.id {
  font-size: var(--text-facet-label);
  color: var(--soft);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.chev {
  color: var(--soft);
  transition: transform var(--dur-quick) var(--ease-out);
}
.chev.open {
  transform: rotate(90deg);
}
.menu {
  position: absolute;
  top: 110%;
  left: 0;
  z-index: 30;
  min-width: 300px;
  padding: 6px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  box-shadow: var(--dd-shadow);
}
.head {
  font-family: var(--font-mono);
  font-size: var(--text-facet-label);
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--soft);
  padding: 6px 8px;
}
.item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 6px 8px;
  border: none;
  border-radius: var(--r-chip);
  background: none;
  color: var(--ink);
  cursor: default;
  text-align: left;
}
.item:hover {
  background: var(--row-hover);
}
.item.on {
  background: var(--panel);
}
</style>
