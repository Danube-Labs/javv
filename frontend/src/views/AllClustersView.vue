<script setup lang="ts">
/**
 * All clusters — fleet landing page (M9c slice 2; SCREENS §1). Same joined stat grammar as
 * Overview. Every per-cluster number is a server aggregation (facets/freshness/inventory, one
 * set per row); the fleet strip adds those server buckets ACROSS CLUSTERS — the only roll-up
 * available before the v1.1 metrics rollup — never across scanners (the seg lens picks the
 * server's by_scanner split, exactly like Overview). I3: at T<now the store goes `limited`,
 * the screen renders LimitedHistoricalNotice, and no query is emitted (unit-guarded).
 * The cluster cards live in components/dashboards/FleetCards.vue (issue 1347; the table of issue
 * 384 before); the scanner-lens bucket math is the shared pure helper lib/scannerLens.ts.
 */
import { computed, ref, watch } from 'vue'

import FleetAttention from '@/components/dashboards/FleetAttention.vue'
import FleetCards from '@/components/dashboards/FleetCards.vue'
import LimitedHistoricalNotice from '@/components/dashboards/LimitedHistoricalNotice.vue'
import { useAllClustersStore } from '@/stores/allClusters'
import { useStalenessStore } from '@/stores/staleness'
import { useTimeTravelStore } from '@/stores/timeTravel'
import UiSegControl from '@/components/ui/UiSegControl.vue'
import UiCountTo from '@/components/ui/UiCountTo.vue'
import UiSkeleton from '@/components/ui/UiSkeleton.vue'
import { useStretchWidth } from '@/composables/useStretchWidth'
import { CHART_SEV, type Severity } from '@/styles/tokens'
import { freshnessStatus } from '@/system/freshness'
import { facetCount, SCANNER_SWITCH_OPTS, type ScannerLens } from '@/lib/scannerLens'

const KPI_SEVERITIES: Severity[] = ['critical', 'high', 'medium', 'low', 'negligible']
const timeTravel = useTimeTravelStore()
const fleet = useAllClustersStore()
// health chips threshold on the live FLEET-default window (a per-cluster override is the
// banner's concern; this cross-cluster surface uses the one shared default)
const staleness = useStalenessStore()
void staleness.loadFleet()

const scanner = ref<ScannerLens>('all')

/** The header card stretches when the fleet counts arrive (issue 902). */
const headCard = ref<HTMLElement | null>(null)
useStretchWidth(headCard)

watch(
  () => timeTravel.t,
  (t) => void fleet.load(t),
  { immediate: true },
)

/** Fleet strip: per-severity server buckets added across clusters (see header). */
const fleetSev = (sev: Severity) =>
  fleet.rows.reduce((n, r) => n + facetCount(r.facets, 'severity', sev, scanner.value), 0)

const needAttention = computed(
  () =>
    fleet.rows.filter(
      (r) => r.failed || freshnessStatus(r.freshness, staleness.fleetThresholdS) !== 'ok',
    ).length,
)
</script>

<template>
  <div class="screen">
    <div class="screen-head">
      <div ref="headCard" class="head-card head-card-fluid">
        <h1>All clusters</h1>
        <p class="head-note">
          <template v-if="fleet.limited">This page shows the time now only.</template>
          <template v-else>
            The state of all clusters now
            <!-- the counts are not known while the fleet loads: no "0 clusters" in the meantime -->
            <template v-if="!fleet.loading">
              · <b class="mono-cell">{{ fleet.rows.length }}</b>
              cluster{{ fleet.rows.length === 1 ? '' : 's' }}
              <template v-if="fleet.rows.length">
                · <span v-if="needAttention" class="deg-note">{{ needAttention }} need{{ needAttention === 1 ? 's' : '' }} attention</span>
                <template v-else>all healthy</template>
              </template>
            </template>
          </template>
        </p>
      </div>
      <div v-if="!fleet.limited" class="head-actions">
        <UiSegControl v-model="scanner" :options="SCANNER_SWITCH_OPTS" label="Scanner" head />
      </div>
    </div>

    <LimitedHistoricalNotice v-if="fleet.limited" />

    <div v-else-if="fleet.loading" class="skel-stack" aria-busy="true" aria-label="Loading clusters">
      <UiSkeleton :height="96" />
      <UiSkeleton :height="300" />
    </div>

    <p v-else-if="fleet.failed" class="load-error" role="alert">
      JAVV cannot show the clusters. Check the backend connection.
    </p>

    <div v-else-if="fleet.rows.length === 0" class="first-run">
      <h2>No clusters yet</h2>
      <p>
        A cluster shows here when its first scan arrives. Create a scanner token in Settings, then
        deploy the scanners.
      </p>
    </div>

    <template v-else>
      <FleetAttention :scanner="scanner" :threshold-s="staleness.fleetThresholdS" />
      <!-- fleet strip: same joined grammar as Overview, read-only (a fleet severity has no
           single destination — findings are per-cluster; cards below are the drill-down) -->
      <div class="stat-band fleet-band">
        <div class="stat-cell">
          <span class="stat-label"><i class="stat-dot" style="background: var(--slate)" />clusters</span>
          <span class="stat-num"><UiCountTo :value="fleet.rows.length" /></span>
        </div>
        <div v-for="s in KPI_SEVERITIES" :key="s" class="stat-cell">
          <span class="stat-label"><i class="stat-dot" :style="{ background: CHART_SEV[s] }" />{{ s }}</span>
          <span class="stat-num"><UiCountTo :value="fleetSev(s)" /></span>
        </div>
      </div>

      <FleetCards :scanner="scanner" :threshold-s="staleness.fleetThresholdS" />
    </template>
  </div>
</template>

<style scoped>
.screen-head {
  gap: 16px;
  margin-bottom: 18px;
}

/* joined stat band (Nuxt stat grammar) — fleet cells are read-only: no wash, no chevron
   (never dress a cell whose destination doesn't exist) */
/* the joined stat-band SKIN lives in base.css (issue 368) — only this screen's layout here */
.fleet-band {
  grid-template-columns: repeat(6, 1fr);
}

.deg-note {
  color: var(--health-degraded-fg);
  font-weight: 600;
}

.skel-stack > * + * {
  margin-top: 16px;
}
</style>
