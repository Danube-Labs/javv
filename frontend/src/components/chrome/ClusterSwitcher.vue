<script setup lang="ts">
/** The prototype's cluster switcher: glyph + name + mono cluster_id, dropdown per cluster_id. The
 * dot before the name gives the state of the selected cluster (issue 1347, `clusterDot`). */
import { computed } from 'vue'

import ClusterGlyph from '@/components/chrome/ClusterGlyph.vue'
import ClusterMenu from '@/components/chrome/ClusterMenu.vue'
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
</script>

<template>
  <UiDropdown v-if="selected" class="cluster-dd">
    <template #trigger="{ toggle, open }">
      <button class="cluster-btn bar-control press" @click="toggle">
        <ClusterGlyph :name="selected.cluster_name" :id="selected.cluster_id" />
        <span class="info">
          <span class="name"><i class="cl-dot" :class="`cl-dot--${dot}`" aria-hidden="true" />{{ selected.cluster_name }}</span>
          <span class="id mono">{{ selected.cluster_id }}</span>
        </span>
        <AppIcon name="chevron" :size="14" class="chev" :class="{ open }" />
      </button>
    </template>
    <template #default="{ close }">
      <ClusterMenu
        :clusters="clusterStore.clusters"
        :selected-id="clusterStore.selectedId"
        @select="(id) => { clusterStore.select(id); close() }"
      />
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
/* a deep tone has a weak edge on the slate bar, so the glyph there gets a light rim (issue 1409) */
.cluster-btn .cluster-glyph {
  box-shadow: var(--bar-glyph-rim);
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
</style>
