/**
 * Needs attention on All clusters (issue 1347, operator rulings of 2026-12-10): one row for each
 * item in the order KEV, critical, stale; each number the count of one scanner; the whole row a
 * link that names its cluster; a white, calm card with no item; the amber edge (level 2) only
 * with an item, and no motion.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { flushPromises, mount } from '@vue/test-utils'
import { parse as parseSfc } from '@vue/compiler-sfc'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import FleetAttention from '@/components/dashboards/FleetAttention.vue'
import type { ScannerLens } from '@/lib/scannerLens'
import { useAllClustersStore, type ClusterRow } from '@/stores/allClusters'
import { useClusterStore } from '@/stores/cluster'

const DAY = 86_400
const b = (key: string, trivy: number, grype: number) => ({ key, count: trivy + grype, by_scanner: { trivy, grype } })
const fresh = (silentS: number) => [
  { scanner: 'trivy', last_ingest_at: '2026-12-01T00:00:00Z', silent_for_seconds: silentS },
  { scanner: 'grype', last_ingest_at: '2026-12-01T00:00:00Z', silent_for_seconds: silentS },
]
function row(id: string, over: Partial<ClusterRow> = {}): ClusterRow {
  return {
    cluster_id: `c-${id}`,
    cluster_name: id,
    facets: {},
    freshness: fresh(3600),
    imagesCount: 1,
    replicas: 1,
    failed: false,
    schedule: { last_scan_at: null, warns_at: null, retires_at: null },
    ...over,
  } as ClusterRow
}
const ALPHA = row('alpha', { facets: { kev: [b('true', 0, 53)], severity: [b('critical', 478, 735)] } })
const BETA = row('beta', { facets: { severity: [b('critical', 10, 4)] }, freshness: fresh(38 * DAY) })

const router = createRouter({
  history: createMemoryHistory(),
  routes: ['/', '/findings', '/scanner-status'].map((path) => ({ path, component: { template: '<div />' } })),
})
function mountList(rows: ClusterRow[], scanner: ScannerLens = 'all') {
  useAllClustersStore().rows = rows
  return mount(FleetAttention, { props: { scanner, thresholdS: 3 * DAY }, global: { plugins: [router] } })
}
const texts = (w: ReturnType<typeof mount>) => w.findAll('.att-text').map((t) => t.text().replace(/\s+/g, ' '))
const hrefs = (w: ReturnType<typeof mount>) =>
  w.findAll('a.att-row').map((a) => {
    const u = new URL(a.attributes('href') ?? '', 'http://x')
    return [u.pathname, Object.fromEntries(u.searchParams)]
  })

beforeEach(() => setActivePinia(createPinia()))

describe('Needs attention', () => {
  it('lists KEV, then critical, then stale, each with the link to its evidence', () => {
    const w = mountList([ALPHA, BETA])
    expect(texts(w)).toEqual([
      'grype reports 53 findings on known-exploited vulnerabilities (KEV) in alpha.',
      'alpha has the most critical findings: 735 from grype and 478 from trivy.',
      '1 of 2 clusters is stale. One or more of its scanners sent no data for 38 days or more.',
    ])
    expect(hrefs(w)).toEqual([
      ['/findings', { cluster: 'c-alpha', scanner: 'grype', attr: 'kev' }],
      ['/findings', { cluster: 'c-alpha', severity: 'critical' }],
      ['/scanner-status', { cluster: 'c-beta' }],
    ])
    expect(w.findAll('.att-go').map((g) => g.text())).toEqual([
      'Open these findings',
      'Open the critical findings',
      'Open the scanner status of beta',
    ])
    expect(w.get('.att-count').attributes('aria-label')).toBe('3 items')
  })

  it('a cluster with one silent scanner of two is stale, and the text does not say that both are silent', () => {
    const one = row('beta', { freshness: [
      { scanner: 'trivy', last_ingest_at: '2026-12-10T00:00:00Z', silent_for_seconds: 600 },
      { scanner: 'grype', last_ingest_at: '2026-11-02T00:00:00Z', silent_for_seconds: 38 * DAY },
    ] })
    const w = mountList([row('alpha'), one])
    expect(texts(w)).toEqual(['1 of 2 clusters is stale. One or more of its scanners sent no data for 38 days or more.'])
  })

  it('no sentence adds the two scanners', () => {
    const w = mountList([ALPHA, BETA])
    expect(w.text()).not.toContain('1,213') // 478 + 735
    expect(w.text()).not.toContain('53 findings on known-exploited vulnerabilities (KEV) in alpha and')
  })

  it('more stale clusters take the plural, and a cluster with a failed read still counts in "of N"', () => {
    const gamma = row('gamma', { freshness: fresh(12 * DAY) })
    const failed = row('delta', { failed: true })
    const beta = row('beta', { freshness: fresh(38 * DAY) })
    const w = mountList([row('alpha'), beta, gamma, failed])
    expect(texts(w)).toEqual(['2 of 4 clusters are stale. In each, one or more scanners sent no data for 12 days or more.'])
    // the link opens the scanner status of the cluster that is silent for the longest time
    expect(hrefs(w)).toEqual([['/scanner-status', { cluster: 'c-beta' }]])
  })

  it('with one scanner on the switch, each row reads that scanner only', () => {
    const w = mountList([ALPHA, BETA], 'trivy')
    expect(texts(w)).toEqual([
      'alpha has the most critical findings: 478 from trivy.',
      '1 of 2 clusters is stale. One or more of its scanners sent no data for 38 days or more.',
    ])
    expect(hrefs(w)[0]).toEqual(['/findings', { cluster: 'c-alpha', severity: 'critical', scanner: 'trivy' }])
  })

  it('with no item, the card is white and calm', () => {
    const w = mountList([row('alpha')])
    expect(w.get('.att').classes()).toContain('calm')
    expect(w.find('.att-list').exists()).toBe(false)
    expect(w.get('.att-none').text()).toBe('No cluster needs attention now.')
    expect(w.get('.att-count').text()).toBe('0')
  })

  it('shows nothing when the page has no cluster', () => {
    expect(mountList([]).find('.att').exists()).toBe(false)
  })

  it('a plain click selects the cluster first, then opens the evidence', async () => {
    await router.push('/')
    const w = mountList([ALPHA, BETA])
    await w.findAll('a.att-row')[2]!.trigger('click', { button: 0 })
    await flushPromises()
    expect(useClusterStore().selectedId).toBe('c-beta')
    expect(router.currentRoute.value.path).toBe('/scanner-status')
  })
})

describe('the attention level (level 2, Edge)', () => {
  const css = parseSfc(readFileSync(join(__dirname, '..', 'components/dashboards/FleetAttention.vue'), 'utf8'))
    .descriptor.styles.map((s) => s.content)
    .join('\n')

  it('the amber edge and the tinted head show only with an item', () => {
    expect(css).toMatch(/\.att:not\(\.calm\) \{\s+border: 1px solid var\(--attention-edge\);/)
    expect(css).toMatch(/\.att:not\(\.calm\) \.att-head \{\s+background: var\(--health-degraded-bg\);/)
  })
  it('has no motion of its own but the hover of a row', () => {
    expect(css).not.toMatch(/animation|@keyframes/)
  })
})
