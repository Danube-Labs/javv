/**
 * Needs attention on All clusters (issue 1347, operator rulings of 2026-12-10): one row for each
 * item in the order KEV, critical, stale, then a failed read (operator ruling 2026-12-11); each number the count of one scanner; the whole row a
 * link that names its cluster; a white, calm card with no item; the amber edge (level 2) only
 * with an item, and no pulse. A row that comes or goes opens or closes its height (issue 1365).
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { flushPromises, mount } from '@vue/test-utils'
import { parse as parseSfc } from '@vue/compiler-sfc'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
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
  routes: ['/', '/findings', '/scanner-status', '/overview'].map((path) => ({ path, component: { template: '<div />' } })),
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
    expect(w.get('.att-list').attributes('role')).toBeUndefined()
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
    // a screen reader hears the count as words; the digit is hidden from it
    expect(w.get('.att-count .sr-only').text()).toBe('3 items')
    expect(w.get('.att-count .sr-only').attributes('aria-hidden')).toBeUndefined()
    expect(w.get('.att-num').attributes('aria-hidden')).toBe('true')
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
    expect(texts(w)).toEqual([
      '2 of 4 clusters are stale. In each, one or more scanners sent no data for 12 days or more.',
      'JAVV cannot read the counts of 1 of 4 clusters.',
    ])
    // the link opens the scanner status of the cluster that is silent for the longest time
    expect(hrefs(w)).toEqual([
      ['/scanner-status', { cluster: 'c-beta' }],
      ['/overview', { cluster: 'c-delta' }],
    ])
    expect(w.findAll('.att-go')[1]!.text()).toBe('Open the overview of delta')
  })

  it('a cluster whose counts failed is still stale when its scanners are silent, as its card says', () => {
    const w = mountList([row('alpha', { failed: true, freshness: fresh(40 * DAY) }), BETA])
    expect(texts(w)).toEqual([
      'beta has critical findings: 10 from trivy and 4 from grype.',
      '2 of 2 clusters are stale. In each, one or more scanners sent no data for 38 days or more.',
      'JAVV cannot read the counts of 1 of 2 clusters.',
    ])
  })

  it('when no count can be read, the card is amber and says so, never white and calm', () => {
    const w = mountList([row('alpha', { failed: true }), row('beta', { failed: true })])
    expect(w.get('.att').classes()).not.toContain('calm')
    expect(texts(w)).toEqual(['JAVV cannot read the counts of 2 of 2 clusters.'])
    expect(w.find('.att-none').exists()).toBe(false)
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
    // the calm text is the one row of the list, so it can open while the last rows close
    expect(w.findAll('.att-list > li')).toHaveLength(1)
    expect(w.find('a.att-row').exists()).toBe(false)
    expect(w.get('.att-list > li .att-none').text()).toBe('No cluster needs attention now.')
    // a screen reader reads the calm text as text, not as a list of one item
    expect(w.get('.att-list').attributes('role')).toBe('none')
    expect(w.get('.att-list > li').attributes('role')).toBe('none')
    expect(w.get('.att-num').text()).toBe('0')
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

const css = parseSfc(readFileSync(join(__dirname, '..', 'components/dashboards/FleetAttention.vue'), 'utf8'))
  .descriptor.styles.map((s) => s.content)
  .join('\n')

describe('the attention level (level 2, Edge)', () => {
  it('the amber edge and the tinted head show only with an item', () => {
    expect(css).toMatch(/\.att:not\(\.calm\) \{\s+border: 1px solid var\(--attention-edge\);/)
    expect(css).toMatch(/\.att:not\(\.calm\) \.att-head \{\s+background: var\(--health-degraded-bg\);/)
  })
  it('the card does not pulse or blink: no animation, only transitions', () => {
    expect(css).not.toMatch(/animation|@keyframes/)
  })
})

/**
 * A row can come or go on a change of the scanner switch. The row then opens or closes its height,
 * and the page under the card moves with it. The operator ruled this on the picker page (2026-12-11,
 * issue 1365). It is a ruled layout motion of DESIGN.md §9, and style-rules.spec.ts permits it in this one
 * file. jsdom runs no CSS transitions, so the test reads the classes and the rules.
 */
describe('the row collapse on a change of the switch', () => {
  const unstubbed = { stubs: { transition: false, 'transition-group': false } }
  const mountLive = (scanner: ScannerLens) => {
    useAllClustersStore().rows = [ALPHA, BETA]
    return mount(FleetAttention, { props: { scanner, thresholdS: 3 * DAY }, global: { plugins: [router], ...unstubbed } })
  }
  const rowOf = (w: ReturnType<typeof mount>, text: string) => w.findAll('.att-list > li').find((li) => li.text().includes(text))

  it('the KEV row closes when the switch goes to the scanner with no KEV finding', async () => {
    const w = mountLive('all')
    await w.setProps({ scanner: 'trivy' })
    const kev = rowOf(w, 'known-exploited')
    expect(kev, 'the leaving row stays in the list while it closes').toBeDefined()
    expect(kev!.classes()).toContain('att-collapse-leave-active')
  })

  it('the KEV row opens when the switch goes to the scanner with KEV findings', async () => {
    const w = mountLive('trivy')
    expect(rowOf(w, 'known-exploited')).toBeUndefined()
    await w.setProps({ scanner: 'grype' })
    expect(rowOf(w, 'known-exploited')!.classes()).toContain('att-collapse-enter-active')
    // a row that stays only changes its text
    expect(rowOf(w, 'most critical findings')!.classes()).not.toContain('att-collapse-enter-active')
  })

  it('when the last rows close, the calm text opens in their place in the same motion', async () => {
    // trivy has no KEV and no critical finding, and no cluster is stale: Trivy has no item
    useAllClustersStore().rows = [row('alpha', { facets: { kev: [b('true', 0, 53)], severity: [b('critical', 0, 735)] } })]
    const w = mount(FleetAttention, { props: { scanner: 'all', thresholdS: 3 * DAY }, global: { plugins: [router], ...unstubbed } })
    expect(w.find('.att-none').exists()).toBe(false)
    await w.setProps({ scanner: 'trivy' })
    expect(rowOf(w, 'known-exploited')!.classes()).toContain('att-collapse-leave-active')
    expect(rowOf(w, 'No cluster needs attention now.')!.classes()).toContain('att-collapse-enter-active')
  })

  it('the row opens and closes its height and its opacity, in --dur-panel on --ease-out', () => {
    expect(css).toMatch(/\.att-list > li \{\s+display: grid;\s+grid-template-rows: 1fr;/)
    expect(css).toMatch(/\.att-clip \{\s+min-height: 0;\s+overflow: hidden;/)
    expect(css).toMatch(
      /\.att-list > li\.att-collapse-enter-active,\s+\.att-list > li\.att-collapse-leave-active \{\s+transition:\s+grid-template-rows var\(--dur-panel\) var\(--ease-out\),\s+opacity var\(--dur-panel\) var\(--ease-out\);/,
    )
    // the start and the end carry the selector of the open row, or `.att-list > li` wins and the
    // row jumps (the picker page showed it)
    expect(css).toMatch(
      /\.att-list > li\.att-collapse-enter-from,\s+\.att-list > li\.att-collapse-leave-to \{\s+grid-template-rows: 0fr;\s+opacity: 0;/,
    )
  })

  it('reduced motion shows the change at once', () => {
    const off = /@media \(prefers-reduced-motion: reduce\) \{[\s\S]*?\n\}/.exec(css)?.[0] ?? ''
    expect(off).toMatch(/\.att-list > li\.att-collapse-enter-active,\s+\.att-list > li\.att-collapse-leave-active \{\s+transition: none;/)
  })
})

/**
 * The words of a row that stays (operator ruling 2026-12-11, issue 1365, gap 2 A). On a change of the
 * switch, they fade through as the scanner boxes do. useFadeThrough runs the motion, and
 * use-fade-through.spec.ts tests it. The rows that come or go still open or close at the click. New data with the same words
 * does not move a row.
 */
describe('the words of a row that stays', () => {
  let anims: { el: Element; end: () => void }[] = []
  beforeEach(() => {
    anims = []
    Object.defineProperty(window, 'matchMedia', { configurable: true, value: (q: string) => ({ matches: false, media: q }) })
    HTMLElement.prototype.animate = function (this: HTMLElement) {
      let end!: () => void
      const finished = new Promise<void>((res) => (end = res))
      anims.push({ el: this, end })
      return { finished, cancel: () => {} } as unknown as Animation
    }
    HTMLElement.prototype.getAnimations = () => []
  })
  afterEach(() => {
    Reflect.deleteProperty(window, 'matchMedia')
    Reflect.deleteProperty(HTMLElement.prototype, 'animate')
    Reflect.deleteProperty(HTMLElement.prototype, 'getAnimations')
  })

  it('the critical row keeps its old words while they fade out, then shows the new ones', async () => {
    const w = mountList([ALPHA, BETA], 'all')
    await w.setProps({ scanner: 'trivy' })
    const critical = () => texts(w).find((t) => t.includes('most critical findings'))
    expect(critical()).toBe('alpha has the most critical findings: 735 from grype and 478 from trivy.')
    // only the words of the row that changed fade. The stale row keeps its words and does not move.
    expect(anims.map((a) => a.el.textContent)).toEqual(['alpha has the most critical findings: 735 from grype and 478 from trivy.'])
    anims.forEach((a) => a.end())
    await flushPromises()
    expect(critical()).toBe('alpha has the most critical findings: 478 from trivy.')
  })

  it('new data with the same words does not move a row', async () => {
    const w = mountList([ALPHA, BETA], 'all')
    useAllClustersStore().rows = [{ ...ALPHA }, { ...BETA }]
    await flushPromises()
    expect(anims).toHaveLength(0)
    expect(w.findAll('.att-text')).toHaveLength(3)
  })
})
