<script setup lang="ts">
/**
 * The cluster switch of a dashboard (issue 1409, K2 on pictures): a head button with the glyph,
 * the name and a chevron, next to the scanner switch. It opens THE menu of the clusters
 * (`ClusterMenu`), and a pick selects the cluster of the top bar, so the switch, the top bar and
 * the `?cluster=` of the URL keep one state. Each panel reads that cluster, as before.
 */
import ClusterGlyph from '@/components/chrome/ClusterGlyph.vue'
import ClusterMenu from '@/components/chrome/ClusterMenu.vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDropdown from '@/components/ui/UiDropdown.vue'
import { useClusterStore } from '@/stores/cluster'

const clusterStore = useClusterStore()
</script>

<template>
  <UiDropdown v-if="clusterStore.selected" class="dash-cluster">
    <template #trigger="{ toggle, open }">
      <UiButton
        variant="control"
        head
        class="dash-cluster-btn"
        :aria-label="`Cluster: ${clusterStore.selected.cluster_name}`"
        :aria-expanded="open"
        @click="toggle"
      >
        <ClusterGlyph :name="clusterStore.selected.cluster_name" :id="clusterStore.selected.cluster_id" small />
        <span class="dash-cluster-name">{{ clusterStore.selected.cluster_name }}</span>
        <AppIcon name="chevron" :size="13" class="dash-cluster-chev" :class="{ open }" />
      </UiButton>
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
/* the head height of 30px (issue 1039): the 24px glyph leaves 2px of padding above and below */
.dash-cluster-btn {
  gap: 8px;
  padding-top: 2px;
  padding-bottom: 2px;
  padding-left: 2px;
}
/* a long cluster name gives way, so the head keeps its line */
.dash-cluster-name {
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dash-cluster-chev {
  color: var(--soft);
  transition: transform var(--dur-quick) var(--ease-out);
}
.dash-cluster-chev.open {
  transform: rotate(90deg);
}
@media (prefers-reduced-motion: reduce) {
  .dash-cluster-chev {
    transition: none;
  }
}
</style>
