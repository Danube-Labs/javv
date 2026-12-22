<script setup lang="ts">
/**
 * The cluster cards of All clusters (issue 1347, concept B, operator rulings of 2026-12-10 on the
 * live page): one card for each cluster, two on a line, and in each card one box for each scanner.
 * Each number is a server facet of ONE scanner, read through `by_scanner`: the two scanners are
 * never merged. Each count is a link to the findings behind it, and the address names the cluster,
 * so a new tab opens the right one.
 *
 * Three link layers (DESIGN.md §5, clickable cards): the name covers the card with its `::after`
 * and opens the Overview; a scanner box sits above it, and its total covers the box and opens the
 * findings of that scanner; the count links sit above the box.
 */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'

import ClusterGlyph from '@/components/chrome/ClusterGlyph.vue'
import DotWord from '@/components/chips/DotWord.vue'
import HealthChip from '@/components/chips/HealthChip.vue'
import ScannerTag from '@/components/chips/ScannerTag.vue'
import SevLetter from '@/components/chips/SevLetter.vue'
import MixBar from '@/components/dashboards/MixBar.vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import RowLink from '@/components/ui/RowLink.vue'
import UiCountTo from '@/components/ui/UiCountTo.vue'
import { useFadeThrough } from '@/composables/useFadeThrough'
import { useNow } from '@/composables/useNow'
import { clusterToneClass } from '@/lib/clusterColor'
import { facetCount, fmt, type ScannerLens } from '@/lib/scannerLens'
import { useAllClustersStore, type ClusterRow } from '@/stores/allClusters'
import { useClusterStore } from '@/stores/cluster'
import type { Severity } from '@/styles/tokens'
import { silentFor } from '@/system/freshness'
import { RETIREMENT_TICK_MS, retirementChip, retirementStatus } from '@/system/retirement'

const props = defineProps<{ scanner: ScannerLens; thresholdS: number }>()

const SCANNERS = ['trivy', 'grype'] as const
type Scanner = (typeof SCANNERS)[number]
const MIX: Severity[] = ['critical', 'high', 'medium', 'low', 'negligible', 'unknown']
/** the severities under the three large numbers, as a tag with the first letter */
const MINOR: Severity[] = ['medium', 'low', 'negligible', 'unknown']

const router = useRouter()
const clusterStore = useClusterStore()
const fleet = useAllClustersStore()
// the retirement countdown per cluster, inside its warning window only (issue 765). It moves on
// the banner's tick, from the list the banner re-reads, so a cluster that scans again loses its
// chip without a reload (issue 787)
const now = useNow(RETIREMENT_TICK_MS)
const retiring = computed(() => {
  const listed = new Map(clusterStore.clusters.map((c) => [c.cluster_id, c]))
  return new Map(
    fleet.rows.map((r) => [
      r.cluster_id,
      retirementChip(retirementStatus(listed.get(r.cluster_id) ?? r.schedule, now.value), fleet.rows.length === 1),
    ]),
  )
})

const root = ref<HTMLElement | null>(null)
/** the switch as the boxes show it. On a change, the boxes fade out, take the new choice, and fade
 * in (issue 1365). The box that stays is not made again, so it keeps its numbers. */
const shownLens = useFadeThrough(
  () => props.scanner,
  () => [...(root.value?.querySelectorAll<HTMLElement>('.fc-scanners') ?? [])],
)
const scanners = computed<readonly Scanner[]>(() => (shownLens.value === 'all' ? SCANNERS : [shownLens.value]))
/** the scanner of the switch in a link, so the link opens the findings that its number counts */
const lensQuery = computed((): Record<string, string> => {
  if (shownLens.value === 'all') return {}
  return { scanner: shownLens.value }
})

/** one scanner's count of a facet bucket, never a sum of the two */
const per = (row: ClusterRow, facet: string, key: string, sc: Scanner) => facetCount(row.facets, facet, key, sc)
/** the foot of a card takes the new choice with its boxes, after the fade out (issue 1365) */
const lens = (row: ClusterRow, facet: string, key: string) => facetCount(row.facets, facet, key, shownLens.value)
const total = (row: ClusterRow, sc: Scanner) => per(row, 'present', 'true', sc)
const mixFor = (row: ClusterRow, sc: Scanner) =>
  Object.fromEntries(MIX.map((s) => [s, per(row, 'severity', s, sc)])) as Partial<Record<Severity, number>>
const pctOf = (n: number, of: number) => (of === 0 ? 0 : Math.round((n / of) * 100))
/** a disagreement is one vulnerability that the two scanners report with other severities: each
 * scanner holds one finding of it, so the count of one scanner is the count of vulnerabilities */
const disagreeVulns = (row: ClusterRow) => Math.max(...SCANNERS.map((sc) => per(row, 'disagree', 'true', sc)))
/** the acknowledged and handled share of the findings, as the triage cell of the table had it */
function triaged(row: ClusterRow): number {
  const s = (k: string) => lens(row, 'state', k)
  const done = s('acknowledged') + s('resolved') + s('not_affected') + s('risk_accepted')
  const all = done + s('open') + s('stale')
  return all === 0 ? 0 : Math.round((done / all) * 100)
}
/** the freshness row of the scanner that sent data last */
function lastIn(row: ClusterRow) {
  return row.freshness
    .filter((r) => r.last_ingest_at !== null)
    .sort((a, b) => (a.silent_for_seconds ?? 0) - (b.silent_for_seconds ?? 0))[0]
}
const lastScan = (row: ClusterRow) => {
  const r = lastIn(row)
  return r ? `${silentFor(r.silent_for_seconds)} ago` : 'never'
}
const inventory = (row: ClusterRow) =>
  [row.imagesCount === null ? null : `${fmt(row.imagesCount)} images`, row.replicas === null ? null : `${fmt(row.replicas)} replicas`]
    .filter(Boolean)
    .join(' · ')

function open(row: ClusterRow) {
  clusterStore.select(row.cluster_id)
  void router.push('/overview')
}
// the address a new tab needs: the shell restores the cluster from the query on a cold load.
// A plain click still goes through `open`, which selects first and then navigates.
const overviewRoute = (row: ClusterRow) => ({ path: '/overview', query: { cluster: row.cluster_id } })
const findingsRoute = (row: ClusterRow, q: Record<string, string>) => ({
  path: '/findings',
  query: { cluster: row.cluster_id, ...q },
})
function goFindings(row: ClusterRow, q: Record<string, string>) {
  clusterStore.select(row.cluster_id)
  void router.push({ path: '/findings', query: q })
}
</script>

<template>
  <section ref="root" class="fleet-cards">
    <article v-for="row in fleet.rows" :key="row.cluster_id" class="card fc-card press-card" :class="clusterToneClass(row.cluster_id)">
      <header class="fc-head">
        <ClusterGlyph :name="row.cluster_name" :id="row.cluster_id" />
        <div class="fc-id">
          <span class="fc-name-line">
            <RowLink class="fc-title press-card-link" :to="overviewRoute(row)" :title="`Open the overview of ${row.cluster_name}`" @open="open(row)">
              <span class="fc-name">{{ row.cluster_name }}<AppIcon class="cell-go" name="chevron" :size="12" /></span>
            </RowLink>
            <DotWord
              v-if="retiring.get(row.cluster_id)"
              :tone="retiring.get(row.cluster_id)!.tone"
              :label="retiring.get(row.cluster_id)!.label"
            />
          </span>
          <span class="fc-sub">{{ inventory(row) || row.cluster_id }}</span>
        </div>
        <div class="fc-state">
          <HealthChip :rows="row.freshness" :threshold-s="thresholdS" />
          <span class="fc-sub">Last scan: {{ lastScan(row) }}</span>
        </div>
      </header>

      <p v-if="row.failed" class="fc-failed">JAVV cannot read the counts of this cluster.</p>

      <template v-else>
        <div class="fc-scanners" :class="{ one: scanners.length === 1 }">
          <div v-for="sc in scanners" :key="sc" class="fc-sc press-card" :class="`fc-sc-${sc}`" role="group" :aria-label="`${sc} on ${row.cluster_name}`">
            <div class="fc-sc-head">
              <ScannerTag :name="sc" />
              <RowLink
                class="fc-sc-main press-card-link"
                :to="findingsRoute(row, { scanner: sc })"
                :title="`Open the ${sc} findings of ${row.cluster_name}`"
                @open="goFindings(row, { scanner: sc })"
              >
                <span class="fc-sc-total"><b class="mono-cell"><UiCountTo :value="total(row, sc)" /></b> findings<AppIcon class="fc-sc-go" name="chevron" :size="11" /></span>
              </RowLink>
            </div>
            <dl class="fc-kpis">
              <div>
                <dt>Critical</dt>
                <dd>
                  <RowLink class="press" :to="findingsRoute(row, { scanner: sc, severity: 'critical' })" @open="goFindings(row, { scanner: sc, severity: 'critical' })">
                    <span class="mono-cell fc-num" :class="{ 'fc-alarm': per(row, 'severity', 'critical', sc) > 0 }"><UiCountTo :value="per(row, 'severity', 'critical', sc)" /></span>
                  </RowLink>
                </dd>
              </div>
              <div>
                <dt>High</dt>
                <dd>
                  <RowLink class="press" :to="findingsRoute(row, { scanner: sc, severity: 'high' })" @open="goFindings(row, { scanner: sc, severity: 'high' })">
                    <span class="mono-cell fc-num"><UiCountTo :value="per(row, 'severity', 'high', sc)" /></span>
                  </RowLink>
                </dd>
              </div>
              <div>
                <dt>KEV</dt>
                <dd>
                  <RowLink class="press" :to="findingsRoute(row, { scanner: sc, attr: 'kev' })" @open="goFindings(row, { scanner: sc, attr: 'kev' })">
                    <span class="mono-cell fc-num" :class="{ 'fc-alarm': per(row, 'kev', 'true', sc) > 0 }"><UiCountTo :value="per(row, 'kev', 'true', sc)" /></span>
                  </RowLink>
                </dd>
              </div>
            </dl>
            <ul class="fc-tags" aria-label="The other severities">
              <li v-for="s in MINOR" :key="s">
                <RowLink class="press" :to="findingsRoute(row, { scanner: sc, severity: s })" @open="goFindings(row, { scanner: sc, severity: s })">
                  <SevLetter :level="s" /><span class="mono-cell"><UiCountTo :value="per(row, 'severity', s, sc)" /></span>
                </RowLink>
              </li>
            </ul>
            <MixBar :counts="mixFor(row, sc)" :attribution="sc" />
            <RowLink class="press" :to="findingsRoute(row, { scanner: sc, attr: 'fixable' })" @open="goFindings(row, { scanner: sc, attr: 'fixable' })">
              <span class="fc-sub">Fix available: <b class="mono-cell fc-ink">{{ fmt(per(row, 'fixable', 'true', sc)) }}</b> ({{ pctOf(per(row, 'fixable', 'true', sc), total(row, sc)) }}%)</span>
            </RowLink>
          </div>
        </div>
        <footer class="fc-foot">
          <RowLink class="press" :to="findingsRoute(row, { state: 'open', ...lensQuery })" @open="goFindings(row, { state: 'open', ...lensQuery })">
            <span>Triaged: <b class="mono-cell"><UiCountTo :value="triaged(row)" suffix="%" /></b></span>
          </RowLink>
          <RowLink class="press" :to="findingsRoute(row, { attr: 'disagree', ...lensQuery })" @open="goFindings(row, { attr: 'disagree', ...lensQuery })">
            <span>The scanners disagree on the severity of <b class="mono-cell"><UiCountTo :value="disagreeVulns(row)" /></b> vulnerabilities (<UiCountTo :value="lens(row, 'disagree', 'true')" /> findings).</span>
          </RowLink>
        </footer>
      </template>
    </article>
  </section>
</template>

<style scoped>
/* two cards on a line (operator 2026-12-10, after the Command Center of DefectDojo) */
.fleet-cards {
  margin-top: 16px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
/* a clickable card keeps its white fill on hover, so the tint of a scanner box shows (DESIGN.md
   §5, issue 1004); it shows its hover by its edge */
.fc-card {
  position: relative;
  container-type: inline-size;
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 22px 24px 18px;
  border-color: transparent;
  transition:
    border-color var(--dur-quick) var(--ease-out),
    translate var(--dur-quick) var(--ease-out);
}
.fc-card:hover {
  border-color: var(--control-hover-line);
}
/* a press of the name sinks the card 1px, a press of a scanner box sinks that box, and a press of
   a count or a foot link sinks that link (operator ruling 2026-12-11, issue 1347): the .press-card
   and .press skins of base.css (issue 1409). The white fill stays. The skin moves translate, which an inline link does not
   take, so the links are inline blocks; :where keeps the inline-flex of the tags */
.fc-card :deep(:where(.row-link.press)) {
  display: inline-block;
}
/* the focus ring goes around the card, not around the name too */
.fc-title:focus-visible {
  outline: none;
}
.fc-card:has(.fc-title:focus-visible) {
  outline: var(--focus-ring);
  outline-offset: 1px;
}
/* the name opens the Overview, and its ::after makes the whole card that link */
.fc-title::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
}
/* the head is a band of the tone of the cluster (issue 1409, option A3): 10% of the tone on the
   card, with a line of 25% (tokens.css). It spans the card, so it takes the inner radius of the card */
.fc-head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: -22px -24px 16px;
  padding: 16px 24px;
  border-radius: calc(var(--r) - 1px) calc(var(--r) - 1px) 0 0;
  background: var(--cl-band);
  border-bottom: 1px solid var(--cl-band-line);
}
.fc-id {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.fc-name-line {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.fc-name {
  font-size: var(--text-card-title);
  font-weight: 600;
  color: var(--ink);
}
.fc-sub {
  display: block;
  color: var(--soft);
  font-size: var(--text-sm);
  white-space: nowrap;
}
.fc-state {
  margin-left: auto;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
}
.fc-failed {
  margin: 0;
  color: var(--soft);
  font-size: var(--text-body);
}

.fc-scanners {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
/* a narrow card stacks its two scanner boxes, so each box keeps its room */
@container (max-width: 680px) {
  .fc-scanners {
    grid-template-columns: minmax(0, 1fr);
  }
}
.fc-scanners.one {
  grid-template-columns: 1fr;
}
/* the box of one scanner: a dashed group inside the card, no fill and no shadow, so it does not
   read as a card of its own (law 6). It sits above the link layer of the card. */
.fc-sc {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 14px;
  padding: 14px 16px 12px;
  border: 1px dashed var(--scanner-box-line);
  border-radius: var(--r-sm);
  transition:
    background var(--dur-quick) var(--ease-out),
    border-color var(--dur-quick) var(--ease-out),
    translate var(--dur-quick) var(--ease-out);
}
.fc-sc :deep(.mix) {
  align-self: stretch;
}
.fc-sc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  align-self: stretch;
}
/* the total opens the findings of this scanner, and its ::after makes the whole box that link */
.fc-sc-main::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
}
.fc-sc :deep(.row-link:not(.fc-sc-main)) {
  position: relative;
  z-index: 1;
}
.fc-sc-total {
  color: var(--soft);
  font-size: var(--text-sm);
}
.fc-sc-total b,
.fc-ink {
  color: var(--ink);
}
.fc-sc-go {
  margin-left: 2px;
  color: var(--dash-muted);
  vertical-align: -1px;
}
.fc-sc:hover .fc-sc-go {
  color: var(--coral-text);
}
.fc-sc-trivy:hover {
  background: var(--scanner-trivy-bg);
  border-color: var(--scanner-trivy-line);
}
.fc-sc-grype:hover {
  background: var(--scanner-grype-bg);
  border-color: var(--scanner-grype-line);
}
.fc-sc-trivy:has(.fc-sc-main:active) {
  background: var(--scanner-trivy-press);
}
.fc-sc-grype:has(.fc-sc-main:active) {
  background: var(--scanner-grype-press);
}
/* the focus ring goes around the box, not around the small total */
.fc-sc-main:focus-visible {
  outline: none;
}
.fc-sc:has(.fc-sc-main:focus-visible) {
  outline: var(--focus-ring);
  outline-offset: 1px;
}

/* the three large numbers: a light weight under small uppercase mono labels. A number of 5 or 6
   digits in a narrow box goes to the next line, so the row never leaves the box. */
.fc-kpis {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 28px;
  margin: 0;
}
.fc-kpis dt {
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  text-transform: uppercase;
  letter-spacing: 0.1em;
  color: var(--soft);
}
.fc-kpis dd {
  margin: 4px 0 0;
}
.fc-num {
  font-size: var(--text-card-kpi);
  font-weight: 500;
  line-height: 1.1;
  color: var(--ink);
  letter-spacing: -0.01em;
}
/* red marks only a critical or KEV count above 0 (law 3) */
.fc-num.fc-alarm {
  color: var(--sev-critical-fg);
}
.fc-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--text-sm);
  color: var(--ink);
}
.fc-tags li :deep(.row-link) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
/* a count shows that it is a link: coral and an underline on hover */
.fc-card :deep(.row-link:not(.fc-title, .fc-sc-main):hover) {
  color: var(--coral-text);
}
.fc-card :deep(.row-link:not(.fc-title, .fc-sc-main):hover) .fc-num,
.fc-card :deep(.row-link:not(.fc-title, .fc-sc-main):hover) b {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.fc-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
  color: var(--soft);
  font-size: var(--text-sm);
}
.fc-foot :deep(.row-link) {
  position: relative;
  z-index: 1;
}
.fc-foot b {
  color: var(--ink);
}
@media (prefers-reduced-motion: reduce) {
  .fc-card,
  .fc-sc {
    transition: none;
  }
}
</style>
