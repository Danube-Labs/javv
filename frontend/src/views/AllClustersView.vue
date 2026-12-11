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
import { ref, watch } from 'vue'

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
              <!-- no health word here: Needs attention gives each cause with a link, and the card of
                   each cluster gives its health (operator ruling Q2 B, 2026-12-11, issue 1347) -->
            </template>
          </template>
        </p>
      </div>
      <div v-if="!fleet.limited" class="head-actions">
        <UiSegControl v-model="scanner" :options="SCANNER_SWITCH_OPTS" label="Scanner" head />
      </div>
    </div>

    <LimitedHistoricalNotice v-if="fleet.limited" />

    <!-- the loading state wears the sizes of the parts it stands in for (issue 1347): Needs
         attention, the strip, then two cluster cards with a box for each scanner. So the page
         does not jump when the data arrives. -->
    <div v-else-if="fleet.loading" class="skel-stack" aria-busy="true" aria-label="Loading clusters">
      <div class="card skel-att">
        <div class="skel-att-head">
          <div class="skel-w28"><UiSkeleton :height="28" radius="sm" /></div>
          <div class="skel-w120"><UiSkeleton :height="12" radius="sm" /></div>
        </div>
        <div v-for="r in 3" :key="r" class="skel-att-row">
          <div class="skel-w28"><UiSkeleton :height="28" radius="sm" /></div>
          <div class="skel-w50"><UiSkeleton :height="12" radius="sm" /></div>
          <div class="skel-w140 skel-end"><UiSkeleton :height="12" radius="sm" /></div>
        </div>
      </div>
      <UiSkeleton :height="87" />
      <div class="skel-cards">
        <div v-for="i in 2" :key="i" class="skel-cell">
          <div class="card skel-card">
            <div class="skel-head">
              <div class="skel-w28"><UiSkeleton :height="28" radius="sm" /></div>
              <div class="skel-lines">
                <div class="skel-w60"><UiSkeleton :height="12" radius="sm" /></div>
                <div class="skel-w100"><UiSkeleton :height="10" radius="sm" /></div>
              </div>
            </div>
            <div class="skel-boxes">
              <div v-for="j in 2" :key="j" class="skel-box">
                <div class="skel-w30"><UiSkeleton :height="12" radius="sm" /></div>
                <div class="skel-nums">
                  <div v-for="k in 3" :key="k" class="skel-num">
                    <UiSkeleton :height="10" radius="sm" />
                    <UiSkeleton :height="30" radius="sm" />
                  </div>
                </div>
                <div class="skel-w60"><UiSkeleton :height="12" radius="sm" /></div>
                <UiSkeleton :height="8" radius="sm" />
                <div class="skel-w40"><UiSkeleton :height="10" radius="sm" /></div>
              </div>
            </div>
            <div class="skel-w70"><UiSkeleton :height="10" radius="sm" /></div>
          </div>
        </div>
      </div>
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

.skel-stack > * + * {
  margin-top: 16px;
}
/* the sizes of the real parts at 1440px: Needs attention 201px, the strip 87px, a card 561px.
   A wide card puts its two boxes side by side and is 346px (FleetCards.vue). */
.skel-cards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.skel-cell {
  container-type: inline-size;
}
.skel-att {
  height: 201px;
  padding: 0;
  overflow: hidden;
}
.skel-att-head,
.skel-att-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 0 20px;
}
.skel-att-head {
  height: 52px;
  border-bottom: 1px solid var(--line);
}
.skel-att-row {
  height: 48px;
}
.skel-att-row + .skel-att-row {
  border-top: 1px solid var(--line);
}
.skel-end {
  margin-left: auto;
}
.skel-card {
  display: flex;
  flex-direction: column;
  gap: 18px;
  height: 561px;
  padding: 22px 24px 18px;
}
.skel-head {
  display: flex;
  align-items: center;
  gap: 12px;
  height: 40px;
}
.skel-lines {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 160px;
}
.skel-box {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
  height: 199px;
  box-sizing: border-box;
  padding: 14px 16px 12px;
  border: 1px dashed var(--scanner-box-line);
  border-radius: var(--r-sm);
}
.skel-box + .skel-box {
  margin-top: -2px;
}
.skel-nums {
  display: flex;
  gap: 28px;
}
.skel-num {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 72px;
}
.skel-w28 {
  width: 28px;
}
.skel-w30 {
  width: 30%;
}
.skel-w40 {
  width: 40%;
}
.skel-w50 {
  width: 50%;
}
.skel-w60 {
  width: 60%;
}
.skel-w70 {
  width: 70%;
}
.skel-w100 {
  width: 100%;
}
.skel-w120 {
  width: 120px;
}
.skel-w140 {
  width: 140px;
}
/* the real card puts its boxes side by side above 680px of content: 680 + 2 x 24 padding + 2 x 1
   edge = 730px of card */
@container (min-width: 731px) {
  .skel-card {
    height: 346px;
  }
  .skel-boxes {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
  }
  .skel-box + .skel-box {
    margin-top: 0;
  }
}
</style>
