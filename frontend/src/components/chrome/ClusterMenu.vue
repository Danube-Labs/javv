<script setup lang="ts">
/**
 * THE menu of the clusters (issue 1409, K2): a head and one row for each cluster, with its glyph,
 * name and mono `cluster_id`. The cluster switcher of the top bar and the cluster switch of a
 * dashboard open this one menu inside their `UiDropdown`. The host selects the cluster, so the two
 * switches keep one state: the cluster of the top bar.
 */
import ClusterGlyph from '@/components/chrome/ClusterGlyph.vue'
import type { ClusterEntry } from '@/stores/cluster'

defineProps<{ clusters: readonly ClusterEntry[]; selectedId: string | null }>()
const emit = defineEmits<{ select: [clusterId: string] }>()
</script>

<template>
  <div class="menu">
    <div class="head">Clusters · by ID</div>
    <button
      v-for="c in clusters"
      :key="c.cluster_id"
      type="button"
      class="item press"
      :class="{ on: c.cluster_id === selectedId }"
      @click="emit('select', c.cluster_id)"
    >
      <ClusterGlyph :name="c.cluster_name" :id="c.cluster_id" small />
      <span class="info">
        <span class="name">{{ c.cluster_name }}</span>
        <span class="id mono">{{ c.cluster_id }}</span>
      </span>
    </button>
  </div>
</template>

<style scoped>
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
</style>
