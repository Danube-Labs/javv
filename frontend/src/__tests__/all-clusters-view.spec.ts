import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'

import LimitedHistoricalNotice from '@/components/dashboards/LimitedHistoricalNotice.vue'
import { useGlobalUrlStamp } from '@/composables/useGlobalUrlStamp'
import { useClusterStore } from '@/stores/cluster'
import { useTimeTravelStore } from '@/stores/timeTravel'
import AllClustersView from '@/views/AllClustersView.vue'

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } })

vi.mock('@/api/generated', async (importOriginal) =>
  (await import('./helpers/mockSdk')).mockSdk(importOriginal, {
    listClustersApiV1ClustersGet: vi.fn<() => Promise<unknown>>(),
    facetFindingsApiV1FindingsFacetsGet: vi.fn<() => Promise<unknown>>(),
    scannerFreshnessApiV1ScannersFreshnessGet: vi.fn<() => Promise<unknown>>(),
    listRunningImagesApiV1ImagesGet: vi.fn<() => Promise<unknown>>(),
    // the health chips threshold on the live fleet timers (M9e banner rework)
    getStalenessApiV1SettingsStalenessGet: vi.fn<() => Promise<unknown>>().mockResolvedValue({
      data: { staleness: { freshness_days: 3, scanner_down_days: 7 }, per_cluster_override: false },
      response: { ok: true, status: 200 },
    }),
  }),
)
vi.mock('@/api/client', () => ({ client: {} }))

import {
  facetFindingsApiV1FindingsFacetsGet,
  listClustersApiV1ClustersGet,
  listRunningImagesApiV1ImagesGet,
  scannerFreshnessApiV1ScannersFreshnessGet,
} from '@/api/generated'

const listMock = vi.mocked(listClustersApiV1ClustersGet)
const facetsMock = vi.mocked(facetFindingsApiV1FindingsFacetsGet)
const freshMock = vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet)
const imagesMock = vi.mocked(listRunningImagesApiV1ImagesGet)

const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: '/', component: { template: '<div />' } },
    { path: '/overview', component: { template: '<div />' } },
  ],
})

const mountView = () => mount(AllClustersView, { global: { plugins: [router] } })

describe('AllClustersView (M9c slice 2)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('T<now replaces the screen with LimitedHistoricalNotice — no cards, no query (I3)', async () => {
    useTimeTravelStore().t = '2026-07-01T00:00:00Z'
    const w = mountView()
    await flushPromises()
    expect(w.findComponent(LimitedHistoricalNotice).exists()).toBe(true)
    expect(w.find('.fc-card').exists()).toBe(false)
    expect(listMock).not.toHaveBeenCalled()
    expect(facetsMock).not.toHaveBeenCalled()
  })

  it('T=now renders a card per cluster with one box and one mix bar PER SCANNER, never merged (issue 1347)', async () => {
    listMock.mockResolvedValue(ok({ clusters: [{ cluster_id: 'c-1', cluster_name: 'prod' }] }) as never)
    facetsMock.mockResolvedValue(
      ok({
        facets: {
          severity: [
            { key: 'critical', count: 3, by_scanner: { trivy: 1, grype: 2 } },
            { key: 'low', count: 5, by_scanner: { trivy: 5 } },
          ],
          present: [{ key: 'true', count: 8, by_scanner: { trivy: 6, grype: 2 } }],
        },
      }) as never,
    )
    freshMock.mockResolvedValue(
      ok({ scanners: [{ scanner: 'trivy', last_ingest_at: '2026-07-10T12:00:00Z', silent_for_seconds: 60 }] }) as never,
    )
    imagesMock.mockResolvedValue(ok({ inventory: { inventory_run_id: 'r1' }, images: [{ replicas: 4 }] }) as never)

    const w = mountView()
    await flushPromises()

    expect(w.findComponent(LimitedHistoricalNotice).exists()).toBe(false)
    const cards = w.findAll('.fc-card')
    expect(cards).toHaveLength(1)
    expect(cards[0]!.text()).toContain('prod')
    const boxes = cards[0]!.findAll('.fc-sc')
    expect(boxes.map((b) => b.attributes('aria-label'))).toEqual(['trivy on prod', 'grype on prod'])
    expect(cards[0]!.findAll('.mix-row')).toHaveLength(2) // one bar for each scanner
    // each box counts its own scanner: 6 and 2 findings, never the 8 of the two together
    expect(boxes.map((b) => b.get('.fc-sc-total').text())).toEqual(['6 findings', '2 findings'])
    // fleet strip: the critical cell shows the server bucket count
    expect(w.find('.fleet-band').text()).toContain('critical')
    expect(cards[0]!.find('.fc-alarm').exists()).toBe(true) // grype reports 2 critical findings
    expect(boxes[0]!.findAll('.fc-num').map((n) => n.text())).toEqual(['1', '0', '0'])
    expect(cards[0]!.text()).toContain('Fix available')
  })

  // a facet that is not in the answer counts as 0, so a card would show a wrong number with no error
  it('reads exactly the facets that it asks for (issue 903)', async () => {
    listMock.mockResolvedValue(ok({ clusters: [{ cluster_id: 'c-1', cluster_name: 'prod' }] }) as never)
    const read = new Set<string>()
    const facets = new Proxy({} as Record<string, unknown>, {
      get(target, key) {
        if (typeof key === 'string' && !key.startsWith('__v_')) read.add(key)
        return Reflect.get(target, key)
      },
    })
    facetsMock.mockResolvedValue(ok({ facets }) as never)
    freshMock.mockResolvedValue(ok({ scanners: [] }) as never)
    imagesMock.mockResolvedValue(ok({ inventory: null, images: [] }) as never)

    const w = mountView()
    await flushPromises()

    expect(w.findAll('.fc-card')).toHaveLength(1)
    const asked = (facetsMock.mock.calls[0]![0] as { query: { fields: string[] } }).query.fields
    expect(read).toEqual(new Set(asked))
  })

  it('the header card shows no cluster count while the fleet loads, then the count (issue 902)', async () => {
    listMock.mockResolvedValue(ok({ clusters: [{ cluster_id: 'c-1', cluster_name: 'prod' }] }) as never)
    let answer!: (v: unknown) => void
    facetsMock.mockReturnValue(new Promise((res) => (answer = res)) as never)
    freshMock.mockResolvedValue(ok({ scanners: [] }) as never)
    imagesMock.mockResolvedValue(ok({ inventory: { inventory_run_id: 'r1' }, images: [] }) as never)
    const w = mountView()
    await flushPromises()
    const note = () => w.get('.head-note').text().replace(/\s+/g, ' ')
    expect(note()).toBe('The state of all clusters now')
    answer(ok({ facets: {} }))
    await flushPromises()
    // the note counts the clusters and gives no health word: Needs attention gives the causes
    // (operator ruling Q2 B, 2026-12-11, issue 1347)
    expect(note()).toBe('The state of all clusters now · 1 cluster')
  })

  it('while the fleet loads, one busy region stands in for Needs attention, the strip and two cards (issue 1347)', async () => {
    listMock.mockResolvedValue(ok({ clusters: [{ cluster_id: 'c-1', cluster_name: 'prod' }] }) as never)
    facetsMock.mockReturnValue(new Promise(() => {}) as never)
    freshMock.mockResolvedValue(ok({ scanners: [] }) as never)
    imagesMock.mockResolvedValue(ok({ inventory: { inventory_run_id: 'r1' }, images: [] }) as never)
    const w = mountView()
    await flushPromises()
    const busy = w.findAll('[aria-busy="true"]')
    expect(busy).toHaveLength(1) // the region announces once
    const region = busy[0]!
    expect(region.attributes('aria-label')).toBe('Loading clusters')
    expect(region.findAll('.skel-att')).toHaveLength(1)
    expect(region.findAll(':scope > .skel').map((s) => s.attributes('style'))).toEqual(['height: 87px;'])
    const cards = region.findAll('.skel-card')
    expect(cards).toHaveLength(2)
    for (const c of cards) expect(c.findAll('.skel-box')).toHaveLength(2)
    // the sizes of the real parts, so the page does not jump when the data arrives
    const css = readFileSync(join(__dirname, '..', 'views/AllClustersView.vue'), 'utf8')
    expect(css).toMatch(/\.skel-att \{[^}]*height: 201px;/)
    expect(css).toMatch(/\.skel-card \{[^}]*height: 561px;/)
    // a wide card puts its boxes side by side, as the real card does above 680px of content
    expect(css).toMatch(/\.skel-cell \{\s+container-type: inline-size;/)
    expect(css).toMatch(/@container \(min-width: 731px\) \{\s+\.skel-card \{\s+height: 346px;/)
    const cardCss = readFileSync(join(__dirname, '..', 'components/dashboards/FleetCards.vue'), 'utf8')
    expect(cardCss).toMatch(/@container \(max-width: 680px\)/)
    expect(w.find('.fc-card').exists()).toBe(false)
  })

  it('no clusters → the cold-start copy, no cards', async () => {
    listMock.mockResolvedValue(ok({ clusters: [] }) as never)
    const w = mountView()
    await flushPromises()
    expect(w.find('.first-run').exists()).toBe(true)
    expect(w.find('.fc-card').exists()).toBe(false)
  })

  /** two clusters with c-1 selected, mounted beside the shell's URL stamp, like the app */
  async function mountFleetInShell() {
    listMock.mockResolvedValue(
      ok({
        clusters: [
          { cluster_id: 'c-1', cluster_name: 'prod' },
          { cluster_id: 'c-2', cluster_name: 'beta' },
        ],
      }) as never,
    )
    facetsMock.mockResolvedValue(ok({ facets: {} }) as never)
    freshMock.mockResolvedValue(ok({ scanners: [] }) as never)
    imagesMock.mockResolvedValue(ok({ inventory: { inventory_run_id: 'r1' }, images: [] }) as never)
    useClusterStore().selectedId = 'c-1'

    const shellRouter = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/clusters', component: AllClustersView },
        // lazy + an async guard, like the app: the navigation spans several ticks
        { path: '/overview', component: () => Promise.resolve({ render: () => h('div') }) },
      ],
    })
    shellRouter.beforeEach(async () => {
      await Promise.resolve()
      return true
    })
    await shellRouter.push('/clusters?cluster=c-1')
    const Shell = defineComponent({
      setup() {
        useGlobalUrlStamp()
        return () => h(RouterView)
      },
    })
    const w = mount(Shell, { global: { plugins: [shellRouter] } })
    await flushPromises()

    return { w, shellRouter }
  }

  // issue 666: the click selects the cluster and opens Overview in one handler; with the
  // shell's URL stamp mounted beside the view, the stamp must not cancel that navigation. The
  // name link covers its card (issue 1347), so a click on the card is a click on that link.
  it('one click on a cluster that is not selected opens its Overview, with that cluster', async () => {
    const { w, shellRouter } = await mountFleetInShell()

    const beta = w.findAll('.fc-card').find((r) => r.text().includes('beta'))
    expect(beta).toBeDefined()
    await beta!.get('a.fc-title').trigger('click')
    await flushPromises()

    expect(shellRouter.currentRoute.value.path).toBe('/overview')
    expect(shellRouter.currentRoute.value.query.cluster).toBe('c-2')
  })
  // issue 674: the name is a real link, so the keyboard reaches the card. Enter on it is a
  // click on the link: select first, then navigate
  it('the cluster name is a link: activating it opens that cluster, and it carries a new-tab address', async () => {
    const { w, shellRouter } = await mountFleetInShell()

    const link = w.findAll('.fc-card a.fc-title').find((a) => a.text().includes('beta'))
    expect(link).toBeDefined()
    expect(link!.attributes('href')).toBe('/overview?cluster=c-2')
    await link!.trigger('click')
    await flushPromises()

    expect(useClusterStore().selectedId).toBe('c-2')
    expect(shellRouter.currentRoute.value.path).toBe('/overview')
    expect(shellRouter.currentRoute.value.query.cluster).toBe('c-2')
  })
})
