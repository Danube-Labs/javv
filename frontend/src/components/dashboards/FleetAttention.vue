<script setup lang="ts">
/**
 * Needs attention on All clusters (issue 1347, operator rulings of 2026-12-10): one card, one row
 * for each item, and the whole row is a link. The item that needs action comes first: the KEV
 * findings (under attack now), then the critical findings, then the stale clusters (a data
 * problem), then the clusters whose counts JAVV cannot read (operator ruling 2026-12-11, issue
 * 1347: without that row, a failed read on each cluster gave a white card that said all is well).
 * All rows show, because people miss content in a closed area. The card is amber
 * (level 2, Edge) only when an item exists: a warning that always looks the same stops being seen.
 *
 * It reads the rows of the cluster cards and sends no request of its own. That is the host-fed
 * case of DESIGN.md §10: its numbers must agree with the cards under it to the row. Each number
 * is the count of ONE scanner; no sentence adds the two scanners.
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import AppIcon, { type IconName } from '@/components/ui/AppIcon.vue'
import { facetCount, fmt, type ScannerLens } from '@/lib/scannerLens'
import { useAllClustersStore, type ClusterRow } from '@/stores/allClusters'
import { useClusterStore } from '@/stores/cluster'
import { freshnessStatus } from '@/system/freshness'

const props = defineProps<{ scanner: ScannerLens; thresholdS: number }>()

type Scanner = 'trivy' | 'grype'
type Tone = 'stale' | 'kev' | 'crit'
/** a part of a sentence: a number in bold, then plain text */
interface Part {
  n?: string
  t: string
}
interface Item {
  key: 'kev' | 'critical' | 'stale' | 'failed'
  tone: Tone
  icon: IconName
  sentence: Part[]
  link: string
  path: string
  query: Record<string, string>
  cluster: string
}
const ORDER: Record<Item['key'], number> = { kev: 0, critical: 1, stale: 2, failed: 3 }

const router = useRouter()
const fleet = useAllClustersStore()
const clusterStore = useClusterStore()

const scanners = computed<Scanner[]>(() => (props.scanner === 'all' ? ['trivy', 'grype'] : [props.scanner]))
const per = (row: ClusterRow, facet: string, key: string, sc: Scanner) => facetCount(row.facets, facet, key, sc)
const silentDays = (row: ClusterRow) =>
  Math.floor(Math.max(0, ...row.freshness.map((r) => r.silent_for_seconds ?? 0)) / 86_400)
const plural = (n: number, one: string, many: string) => (n === 1 ? one : many)

const items = computed<Item[]>(() => {
  const all = fleet.rows.length
  const rows = fleet.rows.filter((r) => !r.failed)
  const out: Item[] = []

  // the freshness read is apart from the counts read, so a cluster whose counts failed can be
  // stale too, and its card says so
  const stale = fleet.rows.filter((r) => freshnessStatus(r.freshness, props.thresholdS) === 'stale')
  if (stale.length > 0) {
    const days = Math.min(...stale.map(silentDays))
    const worst = [...stale].sort((a, b) => silentDays(b) - silentDays(a))[0]!
    out.push({
      key: 'stale',
      tone: 'stale',
      icon: 'clock',
      sentence: [
        { n: `${stale.length}`, t: ' of ' },
        {
          n: `${all}`,
          // a cluster is stale when ONE of its scanners is silent, so the text does not say that
          // all of them are (operator ruling Q3 B, 2026-12-11, issue 1347)
          t: ` ${plural(all, 'cluster', 'clusters')} ${plural(stale.length, 'is', 'are')} stale. ${plural(stale.length, 'One or more of its scanners sent', 'In each, one or more scanners sent')} no data for `,
        },
        { n: `${days}`, t: ` ${plural(days, 'day', 'days')} or more.` },
      ],
      link: `Open the scanner status of ${worst.cluster_name}`,
      path: '/scanner-status',
      query: {},
      cluster: worst.cluster_id,
    })
  }

  const kev = rows
    .flatMap((r) => scanners.value.map((sc) => ({ r, sc, n: per(r, 'kev', 'true', sc) })))
    .sort((a, b) => b.n - a.n)[0]
  if (kev && kev.n > 0) {
    out.push({
      key: 'kev',
      tone: 'kev',
      icon: 'shield',
      sentence: [
        { t: `${kev.sc} reports ` },
        {
          n: fmt(kev.n),
          t: ` ${plural(kev.n, 'finding', 'findings')} on known-exploited vulnerabilities (KEV) in ${kev.r.cluster_name}.`,
        },
      ],
      link: 'Open these findings',
      path: '/findings',
      query: { scanner: kev.sc, attr: 'kev' },
      cluster: kev.r.cluster_id,
    })
  }

  const critOf = (r: ClusterRow) => Math.max(...scanners.value.map((sc) => per(r, 'severity', 'critical', sc)))
  const top = [...rows].sort((a, b) => critOf(b) - critOf(a))[0]
  if (top && critOf(top) > 0) {
    const parts = scanners.value
      .map((sc) => ({ sc, n: per(top, 'severity', 'critical', sc) }))
      .sort((a, b) => b.n - a.n)
    const sentence: Part[] = [
      { t: rows.length > 1 ? `${top.cluster_name} has the most critical findings: ` : `${top.cluster_name} has critical findings: ` },
    ]
    parts.forEach((p, i) => sentence.push({ n: fmt(p.n), t: ` from ${p.sc}${i === parts.length - 1 ? '.' : ' and '}` }))
    out.push({
      key: 'critical',
      tone: 'crit',
      icon: 'alert',
      sentence,
      link: 'Open the critical findings',
      path: '/findings',
      // with one scanner on the switch, the link opens the findings that the sentence counts
      query: props.scanner === 'all' ? { severity: 'critical' } : { severity: 'critical', scanner: props.scanner },
      cluster: top.cluster_id,
    })
  }
  const failed = fleet.rows.filter((r) => r.failed)
  if (failed.length > 0) {
    out.push({
      key: 'failed',
      tone: 'stale',
      icon: 'info',
      sentence: [
        { t: 'JAVV cannot read the counts of ' },
        { n: `${failed.length}`, t: ' of ' },
        { n: `${all}`, t: ` ${plural(all, 'cluster', 'clusters')}.` },
      ],
      link: `Open the overview of ${failed[0]!.cluster_name}`,
      path: '/overview',
      query: {},
      cluster: failed[0]!.cluster_id,
    })
  }
  return out.sort((a, b) => ORDER[a.key] - ORDER[b.key])
})

/** the address names the cluster, so a new tab opens the right one */
const href = (it: Item) => router.resolve({ path: it.path, query: { cluster: it.cluster, ...it.query } }).href
/** a plain click selects the cluster first, as the cards do; a modified click is the browser's */
function go(e: MouseEvent, it: Item) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
  e.preventDefault()
  clusterStore.select(it.cluster)
  void router.push({ path: it.path, query: it.query })
}
</script>

<template>
  <section v-if="fleet.rows.length" class="card att" :class="{ calm: items.length === 0 }" aria-labelledby="att-title">
    <header class="att-head">
      <span class="att-head-ico" aria-hidden="true"><AppIcon name="bell" :size="16" /></span>
      <span class="att-head-title">
        <h2 id="att-title">Needs attention</h2>
        <span class="att-count mono-cell">
          <span class="att-num" aria-hidden="true">{{ items.length }}</span>
          <span class="att-sr">{{ items.length }} {{ plural(items.length, 'item', 'items') }}</span>
        </span>
      </span>
    </header>
    <!-- with no item, the list holds the calm text only: a screen reader reads it as text, not as a list -->
    <TransitionGroup tag="ul" name="att-collapse" class="att-list" :role="items.length ? undefined : 'none'">
      <li v-for="it in items" :key="it.key">
        <div class="att-clip">
          <a class="att-row" :href="href(it)" @click="go($event, it)">
            <span class="att-ico" :class="`tone-${it.tone}`" aria-hidden="true"><AppIcon :name="it.icon" :size="16" /></span>
            <span class="att-text"><template v-for="(p, i) in it.sentence" :key="i"><b v-if="p.n" class="att-n">{{ p.n }}</b>{{ p.t }}</template></span>
            <span class="att-go">{{ it.link }}<AppIcon name="chevron" :size="12" /></span>
          </a>
        </div>
      </li>
      <!-- the calm text is a row of the list too: it opens while the last rows close (issue 1365) -->
      <li v-if="items.length === 0" key="none" role="none">
        <div class="att-clip"><p class="att-none">No cluster needs attention now.</p></div>
      </li>
    </TransitionGroup>
  </section>
</template>

<style scoped>
.att {
  margin-bottom: 16px;
  padding: 0;
  overflow: hidden;
}
.att-head {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 20px;
  border-bottom: 1px solid var(--line);
}
/* the bell sits in a 28px tile on the column of the row icons, on its own layer */
.att-head-ico {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: var(--r-sm);
  background: var(--health-degraded-bg);
  will-change: transform;
}
/* the hue goes on the icon, not on text: the tile holds no words */
.att-head-ico :deep(svg) {
  display: block;
  color: var(--health-degraded-fg);
}
.att-head-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.att-head h2 {
  margin: 0;
  font-size: var(--text-card-title);
  font-weight: 600;
  line-height: 1.2;
  color: var(--ink);
}
.att-count {
  display: inline-grid;
  place-items: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 10px;
  font-size: var(--text-chip);
  font-weight: 700;
  color: var(--soft);
  background: var(--panel);
}
/* the digit: its line box trimmed to the cap height, so the pill centers the ink, not the line */
.att-num {
  display: block;
  line-height: 1;
  text-box: trim-both cap alphabetic;
}
/* the count as words for a screen reader: out of sight, not out of the tree */
.att-sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.att-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.att-list li + li .att-row {
  border-top: 1px solid var(--line);
}
/* a row that comes or goes opens or closes its height, so the page under the card follows it and
   does not jump 49px: on a change of the scanner switch, or when new data adds or removes a row
   (operator ruling 2026-12-11, issue 1365, a ruled layout motion of DESIGN.md §9). The clip lets the
   padding of the row close too. */
.att-list > li {
  display: grid;
  grid-template-rows: 1fr;
}
.att-clip {
  min-height: 0;
  overflow: hidden;
}
.att-list > li.att-collapse-enter-active,
.att-list > li.att-collapse-leave-active {
  transition:
    grid-template-rows var(--dur-panel) var(--ease-out),
    opacity var(--dur-panel) var(--ease-out);
}
/* the selector of the open row is part of these two, or `.att-list > li` wins and the row jumps */
.att-list > li.att-collapse-enter-from,
.att-list > li.att-collapse-leave-to {
  grid-template-rows: 0fr;
  opacity: 0;
}
.att-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 20px;
  color: var(--ink);
  font-size: var(--text-body);
  line-height: 1.5;
  text-decoration: none;
  transition: background var(--dur-quick) var(--ease-out);
}
.att-row:hover {
  background: var(--row-hover);
}
.att-row:active {
  background: var(--control-hover-bg);
}
.att-row:focus-visible {
  outline: var(--focus-ring);
  outline-offset: -2px;
}
/* the icon tile: its own layer and whole pixels, so Chrome draws the glyph sharp and centered */
.att-ico {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: var(--r-sm);
  color: var(--card);
  will-change: transform;
}
.att-ico :deep(svg) {
  display: block;
}
/* solid icons (level 2): the degraded tone, the KEV red, the critical red */
.tone-stale {
  background: var(--health-degraded-dot);
}
.tone-kev {
  background: var(--kev-bg);
}
.tone-crit {
  background: var(--sev-critical-solid);
}
/* a triangle carries its weight low: centered by its box it looks low, so it sits 1px higher */
.tone-crit :deep(svg) {
  transform: translateY(-1px);
}
.att-text {
  flex: 1;
  min-width: 0;
}
.att-n {
  font-family: var(--font-mono);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.att-go {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  color: var(--coral-text);
}
.att-row:hover .att-go {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.att-none {
  margin: 0;
  padding: 12px 20px;
  color: var(--soft);
  font-size: var(--text-body);
}

/* level 2, Edge (operator 2026-12-10): with an item, the head takes the tint of the degraded
   state, the count is a filled pill, the bell is solid, and the card has an amber edge. It does
   not pulse or blink. */
.att:not(.calm) {
  border: 1px solid var(--attention-edge);
}
.att:not(.calm) .att-head {
  background: var(--health-degraded-bg);
  border-bottom-color: var(--attention-head-line);
}
.att:not(.calm) .att-head-ico,
.att:not(.calm) .att-count {
  color: var(--card);
  background: var(--health-degraded-dot);
}
.att:not(.calm) .att-head-ico :deep(svg) {
  color: var(--card);
}
.att:not(.calm) .att-head h2 {
  color: var(--health-degraded-fg);
}
@media (prefers-reduced-motion: reduce) {
  .att-row {
    transition: none;
  }
  .att-list > li.att-collapse-enter-active,
  .att-list > li.att-collapse-leave-active {
    transition: none;
  }
}
</style>
