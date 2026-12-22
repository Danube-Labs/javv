/**
 * One dashboard (issue 440, S7). The placement rules are pure (`dashboards/layout.ts`), so they
 * are tested as units: the reading order, the grid cell of each panel, the rows of a height
 * name, the scanner a pinned panel keeps. The view is mounted on a catalog of three stub panels
 * with the heights of the real catalog, so the test reads the props a panel gets, not the panel:
 * the cluster, T, the window and the scanner. A dashboard that the server does not give (404,
 * decision Q3) is the "not found" page.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineComponent, h } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

/** a stub panel: its props, and how many times it rendered (a new prop object renders it again) */
const Probe = defineComponent({
  props: ['scanner', 'query', 'clusterId', 't', 'windowDays', 'pageSize', 'filters'],
  setup(props) {
    let renders = 0
    return () => h('div', { class: 'probe', 'data-props': JSON.stringify(props), 'data-renders': String(++renders) })
  },
})

vi.mock('@/dashboards/catalog', () => ({
  panelById: (id: string) =>
    ({
      'findings-summary': {
        id: 'findings-summary',
        name: 'Findings summary',
        line: 'one line',
        component: Probe,
        heights: { short: 7 },
        usesScanner: true,
        framed: false,
        takesFilters: true,
        props: (ctx: { clusterId: string; t: string | null; scanner: string; windowDays: number; filters?: unknown }) => ({
          scanner: ctx.scanner,
          query: { cluster_id: ctx.clusterId, ...(ctx.t ? { as_of: ctx.t } : {}) },
          windowDays: ctx.windowDays,
          ...(ctx.filters ? { filters: ctx.filters } : {}),
        }),
      },
      'top-components': {
        id: 'top-components',
        name: 'Top components',
        line: 'one line',
        component: Probe,
        heights: { short: 13, tall: 26 },
        usesScanner: true,
        framed: false,
        props: (ctx: { scanner: string; height: string }) => ({
          scanner: ctx.scanner,
          pageSize: ctx.height === 'tall' ? 20 : 10,
        }),
      },
      'triage-progress': {
        id: 'triage-progress',
        name: 'Triage progress',
        line: 'For each severity, how many findings people have triaged.',
        component: Probe,
        heights: { short: 10 },
        usesScanner: false,
        framed: true,
        props: (ctx: { clusterId: string }) => ({ query: { cluster_id: ctx.clusterId } }),
      },
      // the panel that counts images, not findings (issue 1293)
      'scan-ingest': {
        id: 'scan-ingest',
        name: 'Scan ingest',
        line: 'one line',
        component: Probe,
        heights: { short: 4 },
        usesScanner: true,
        framed: false,
        takesFilters: true,
        counts: 'images',
        props: () => ({}),
      },
      // the panel with audit filters (issue 1063)
      'triage-activity': {
        id: 'triage-activity',
        name: 'Triage activity',
        line: 'one line',
        component: Probe,
        heights: { short: 5 },
        usesScanner: false,
        framed: false,
        takesFilters: false,
        takesAuditFilters: true,
        props: (ctx: { clusterId: string }) => ({ query: { cluster_id: ctx.clusterId } }),
      },
    })[id],
}))
vi.mock('@/api/generated', () => ({
  getDashboardApiV1DashboardsDashboardIdGet: vi.fn<(...args: unknown[]) => Promise<unknown>>(),
}))
vi.mock('@/api/client', () => ({ client: {} }))

import type { DashboardPanel } from '@/api/generated'
import { getDashboardApiV1DashboardsDashboardIdGet } from '@/api/generated'
import { changedLine, countedScanner, isPinned, pageBlocks, panelScanner, placePanels, sharingLine } from '@/dashboards/layout'
import { logger } from '@/lib/logger'
import { useClusterStore } from '@/stores/cluster'
import { useTimeTravelStore } from '@/stores/timeTravel'
import DashboardView from '@/views/DashboardView.vue'

const ID = 'a'.repeat(32)
const PANELS: DashboardPanel[] = [
  { panel: 'top-components', x: 1, y: 7, w: 1, h: 'tall' },
  { panel: 'findings-summary', x: 0, y: 0, w: 2, h: 'short' },
  { panel: 'findings-summary', x: 0, y: 7, w: 1, h: 'short', scanner: 'grype' },
  { panel: 'triage-progress', x: 0, y: 14, w: 1, h: 'short' },
]
const DOC = {
  dashboard_id: ID,
  name: 'Weekly risk review',
  description: 'What the security leads look at on Monday.',
  owner: 'lead',
  scanner: 'trivy',
  panels: PANELS,
  sharing: 'everyone',
  roles: [],
  updated_at: new Date().toISOString(),
  updated_by: 'lead',
}

const answer = (status: number, data?: unknown) =>
  ({ data, request: {}, response: { ok: status < 300, status } }) as never

async function mountView(query = '', id = ID) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/dashboards/:id', component: DashboardView },
      { path: '/:any(.*)*', name: 'overview', component: { template: '<div />' } },
    ],
  })
  await router.push(`/dashboards/${id}${query}`)
  const w = mount(DashboardView, { global: { plugins: [router, [PrimeVue, { unstyled: true }]] } })
  await flushPromises()
  return { w, router }
}

function probeProps(w: ReturnType<typeof mount>) {
  return w.findAll('.dash-cell').map((c) => ({
    panel: c.attributes('data-panel'),
    props: JSON.parse(c.find('.probe').attributes('data-props')!),
  }))
}

function renders(w: ReturnType<typeof mount>) {
  return w.findAll('.probe').map((p) => Number(p.attributes('data-renders')))
}

/** the heights and the scanner data of each panel in catalog.py, which a spec keeps equal to the
 * frontend catalog */
function backendCatalog(): Map<string, { heights: Record<string, number>; usesScanner: boolean }> {
  const text = readFileSync(resolve(process.cwd(), '..', 'backend/src/backend/dashboards/catalog.py'), 'utf8')
  const panels = new Map<string, { heights: Record<string, number>; usesScanner: boolean }>()
  for (const m of text.matchAll(/^\s+"([\w-]+)": CatalogPanel\(\{([^}]*)\}, uses_scanner=(True|False)\),$/gm)) {
    const heights: Record<string, number> = {}
    for (const hm of m[2]!.matchAll(/"(\w+)": (\d+)/g)) heights[hm[1]!] = Number(hm[2])
    panels.set(m[1]!, { heights, usesScanner: m[3] === 'True' })
  }
  return panels
}

beforeEach(() => {
  setActivePinia(createPinia())
  const clusters = useClusterStore()
  clusters.clusters = [{ cluster_id: 'c-1', cluster_name: 'alpha' }] as never
  clusters.selectedId = 'c-1'
  vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, DOC))
})
afterEach(() => vi.clearAllMocks())

describe('layout', () => {
  it('the stub panels have the heights and the scanner data of the real catalog', () => {
    const real = backendCatalog()
    for (const id of ['findings-summary', 'top-components', 'triage-progress']) {
      const stub = placePanels([{ panel: id as never, x: 0, y: 0, w: 1, h: 'short' }])[0]!.panel
      expect({ heights: stub.heights, usesScanner: stub.usesScanner }).toEqual(real.get(id))
    }
  })

  it('reads the panels in order y, then x, and leaves out a panel the catalog does not list', () => {
    const placed = placePanels([...PANELS, { panel: 'gone' as never, x: 0, y: 40, w: 1, h: 'short' }])
    expect(placed.map((p) => [p.stored.x, p.stored.y])).toEqual([
      [0, 0],
      [0, 7],
      [1, 7],
      [0, 14],
    ])
  })

  it('takes the rows from the catalog height that the panel names', () => {
    const [summary, , top] = placePanels(PANELS)
    expect(summary!.rows).toBe(7)
    expect(top!.rows).toBe(26)
  })

  it('a Full panel is a block by itself and closes the block of Half panels above it', () => {
    const blocks = pageBlocks(
      placePanels([
        ...PANELS,
        { panel: 'triage-progress', x: 0, y: 30, w: 2, h: 'short' },
        { panel: 'top-components', x: 1, y: 40, w: 1, h: 'short' },
      ]),
    )
    const ids = blocks.map((b) => ({ full: b.full, columns: b.columns.map((c) => c.map((p) => p.stored.y)) }))
    expect(ids).toEqual([
      { full: true, columns: [[0]] },
      // each column from the top down, whatever rows the panels take
      { full: false, columns: [[7, 14], [7]] },
      { full: true, columns: [[30]] },
      // a Half panel with nothing to its left keeps its column
      { full: false, columns: [[], [40]] },
    ])
    expect(pageBlocks([])).toEqual([])
  })

  it('uses the first catalog height for a height the panel cannot take', () => {
    const [p] = placePanels([{ panel: 'findings-summary', x: 0, y: 0, w: 2, h: 'tall' }])
    expect(p!.rows).toBe(7)
  })

  it('a pinned panel keeps its scanner; any other follows the switch (Q7)', () => {
    expect(panelScanner(PANELS[2]!, 'all')).toBe('grype')
    expect(isPinned(PANELS[2]!)).toBe(true)
    expect(panelScanner(PANELS[1]!, 'trivy')).toBe('trivy')
    expect(panelScanner({ ...PANELS[1]!, scanner: 'dashboard' }, 'all')).toBe('all')
    expect(isPinned({ ...PANELS[1]!, scanner: 'dashboard' })).toBe(false)
  })

  it('a panel without scanner data counts every scanner, pinned or not (issue 999)', () => {
    expect(countedScanner({ usesScanner: true }, { scanner: 'grype' }, 'trivy')).toBe('grype')
    expect(countedScanner({ usesScanner: true }, { scanner: 'dashboard' }, 'trivy')).toBe('trivy')
    expect(countedScanner({ usesScanner: false }, { scanner: 'grype' }, 'trivy')).toBe('all')
  })

  it('names who can see it, and when it changed', () => {
    expect(sharingLine('everyone', [])).toBe('Everyone')
    expect(sharingLine('roles', ['security_lead', 'triager'])).toBe('security lead, triager')
    expect(sharingLine('private', [])).toBe('Only the owner')
    const now = Date.parse('2026-10-25T12:00:00Z')
    expect(changedLine('2026-10-25T09:30:00Z', 'lead', now)).toBe('changed 2 hours ago by lead')
    expect(changedLine(undefined, 'lead', now)).toBe('')
  })
})

describe('the read page', () => {
  it('gives a filtered panel its filters and an unfiltered panel none (issue 999)', async () => {
    const filters = { present: true, exclude_namespace: ['kube-system'] }
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
      answer(200, {
        ...DOC,
        panels: [
          { panel: 'findings-summary', x: 0, y: 0, w: 1, h: 'short', filters },
          { panel: 'findings-summary', x: 1, y: 0, w: 1, h: 'short' },
        ],
      }),
    )
    const { w } = await mountView()
    const [left, right] = probeProps(w)
    expect(left!.props.filters).toEqual(filters)
    expect(right!.props).not.toHaveProperty('filters')
    // the corner button of decision 2 C: only on the panel that has filters
    const cells = w.findAll('.dash-cell')
    expect(cells[0]!.find('.dash-corner button').text()).toBe('1 filter')
    expect(cells[1]!.find('.dash-corner button').exists()).toBe(false)
  })

  it('shows the filters button of a Triage activity panel with audit filters (issue 1063)', async () => {
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
      answer(200, {
        ...DOC,
        panels: [
          { panel: 'triage-activity', x: 0, y: 0, w: 2, h: 'short', audit_filters: { action: ['risk_accept'] } },
          { panel: 'triage-activity', x: 0, y: 5, w: 2, h: 'short' },
        ],
      }),
    )
    const { w } = await mountView()
    const cells = w.findAll('.dash-cell')
    expect(cells[0]!.find('.dash-corner button').text()).toBe('1 filter')
    expect(cells[0]!.find('.dash-corner button').attributes('aria-label')).toBe('1 filter on Triage activity')
    expect(cells[1]!.find('.dash-corner button').exists()).toBe(false)
  })

  it('says that the filters of Scan ingest count scans (issue 1293)', async () => {
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
      answer(200, { ...DOC, panels: [{ panel: 'scan-ingest', x: 0, y: 0, w: 2, h: 'short', filters: { present: true, namespace: ['shop'] } }] }),
    )
    const { w } = await mountView()
    await w.find('.dash-corner button').trigger('click')
    await flushPromises()
    expect(w.find('.pf-intro').text()).toBe('The numbers of this panel count only these images.')
  })

  it('draws each panel with the cluster and the scanner the owner saved', async () => {
    const { w } = await mountView()
    expect(w.find('h1').text()).toBe('Weekly risk review')
    expect(w.find('.dash-meta').text()).toContain('Everyone')
    expect(w.find('.dash-meta').text()).toContain('alpha')
    expect(probeProps(w)).toEqual([
      { panel: 'findings-summary', props: { scanner: 'trivy', query: { cluster_id: 'c-1' }, windowDays: 30 } },
      { panel: 'findings-summary', props: { scanner: 'grype', query: { cluster_id: 'c-1' }, windowDays: 30 } },
      // block by block, the left column first
      { panel: 'triage-progress', props: { query: { cluster_id: 'c-1' } } },
      { panel: 'top-components', props: { scanner: 'trivy', pageSize: 20 } },
    ])
  })

  it('follows the scanner in the URL, and keeps that choice in the URL', async () => {
    const { w, router } = await mountView('?scanner=all&t=x')
    expect(probeProps(w).map((p) => p.props.scanner)).toEqual(['all', 'grype', undefined, 'all'])
    const grype = w.findAll('.head-actions button').find((b) => b.text() === 'grype')!
    await grype.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ scanner: 'grype', t: 'x' })
    expect(probeProps(w).map((p) => p.props.scanner)).toEqual(['grype', 'grype', undefined, 'grype'])
  })

  it('the switch renders again only the panels that follow it', async () => {
    const { w } = await mountView('?scanner=all')
    expect(renders(w)).toEqual([1, 1, 1, 1])
    await w.findAll('.head-actions button').find((b) => b.text() === 'trivy')!.trigger('click')
    await flushPromises()
    // the pinned grype panel and the panel with no scanner data keep their props
    expect(renders(w)).toEqual([2, 1, 1, 2])
  })

  it('shows the pin on a pinned panel only, and frames a panel with no card', async () => {
    const { w } = await mountView()
    const cells = w.findAll('.dash-cell')
    expect(cells.map((c) => c.find('.dash-pin').exists())).toEqual([false, true, false, false])
    expect(cells[1]!.find('.dash-pin').text()).toBe('grype pinned')
    expect(cells[2]!.find('.panel-frame h2').text()).toBe('Triage progress')
  })

  it('gives each panel the T of the time picker', async () => {
    useTimeTravelStore().t = '2026-10-01T00:00:00Z'
    const { w } = await mountView()
    expect(probeProps(w)[0]!.props.query).toEqual({ cluster_id: 'c-1', as_of: '2026-10-01T00:00:00Z' })
  })

  it('a dashboard the server does not give is the "not found" page (Q3)', async () => {
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(404))
    const { w } = await mountView()
    expect(w.text()).toContain('Page not found')
    expect(w.find('.dash-grid').exists()).toBe(false)
  })

  it('while it loads, the head card is on the page, so it can stretch when the name arrives', async () => {
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockImplementationOnce(() => new Promise(() => {}) as never)
    const { w } = await mountView()
    expect(w.find('.head-card h1').text()).toBe('Dashboard')
    expect(w.find('[aria-label="Loading the dashboard"]').exists()).toBe(true)
    expect(w.find('.head-actions').exists()).toBe(false)
  })

  it('a late answer for a dashboard the user left does not replace the one on the page', async () => {
    const OTHER = 'b'.repeat(32)
    let answerFirst: (v: unknown) => void = () => {}
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockImplementation((opts) => {
      const id = (opts as { path: { dashboard_id: string } }).path.dashboard_id
      if (id === ID) return new Promise((done) => (answerFirst = done)) as never
      return Promise.resolve(answer(200, { ...DOC, dashboard_id: OTHER, name: 'Second' }))
    })
    const { w, router } = await mountView()
    await router.push(`/dashboards/${OTHER}`)
    await flushPromises()
    expect(w.find('h1').text()).toBe('Second')
    answerFirst(answer(200, DOC))
    await flushPromises()
    expect(w.find('h1').text()).toBe('Second')
  })

  it('an OK answer with no body it can read says the dashboard is unavailable', async () => {
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200))
    const { w } = await mountView()
    expect(w.find('.load-error').text()).toContain('JAVV cannot show the dashboard')
  })

  it('a refused read says why', async () => {
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(429))
    const { w } = await mountView()
    expect(w.find('.load-error').text()).toBe('The backend is busy. Try again in a few seconds.')
  })

  it('with no cluster, and with no panels, it says so', async () => {
    useClusterStore().selectedId = null as never
    const { w } = await mountView()
    expect(w.text()).toContain('No cluster to show')
    useClusterStore().selectedId = 'c-1'
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, { ...DOC, panels: [] }))
    const again = await mountView()
    expect(again.w.text()).toContain('This dashboard has no panels')
  })
})

describe('the saved cluster (issue 1409)', () => {
  const TWO = [
    { cluster_id: 'c-1', cluster_name: 'alpha' },
    { cluster_id: 'c-2', cluster_name: 'beta' },
  ]
  const savedOn = (cluster_id: string | null) =>
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, { ...DOC, cluster_id }))

  it('each open selects the saved cluster, also from a link to another cluster', async () => {
    const clusters = useClusterStore()
    Object.assign(clusters, { clusters: TWO, selectedId: 'c-1', loaded: true })
    savedOn('c-2')
    const { w } = await mountView('?cluster=c-1')
    expect(clusters.selectedId).toBe('c-2')
    expect(probeProps(w)[0]!.props.query.cluster_id).toBe('c-2')
  })

  it('waits for the cluster list, which the shell reads after the page mounts', async () => {
    const clusters = useClusterStore()
    Object.assign(clusters, { clusters: [], selectedId: null, loaded: false })
    savedOn('c-2')
    await mountView()
    expect(clusters.selectedId).toBeNull()
    // the shell sets the cluster of the link first, then the page sets the saved one
    Object.assign(clusters, { clusters: TWO, selectedId: 'c-1', loaded: true })
    await flushPromises()
    expect(clusters.selectedId).toBe('c-2')
  })

  it('a cluster list that fails first selects the saved cluster when a later read gives the list', async () => {
    const clusters = useClusterStore()
    Object.assign(clusters, { clusters: [], selectedId: null, loaded: true, failed: true })
    savedOn('c-2')
    await mountView()
    expect(clusters.selectedId).toBeNull()
    Object.assign(clusters, { clusters: TWO, selectedId: 'c-1', failed: false })
    await flushPromises()
    expect(clusters.selectedId).toBe('c-2')
  })

  it('a pick in the top bar lasts until the page opens again', async () => {
    const clusters = useClusterStore()
    Object.assign(clusters, { clusters: TWO, selectedId: 'c-1', loaded: true })
    savedOn('c-2')
    const { router } = await mountView()
    clusters.select('c-1')
    await flushPromises()
    expect(clusters.selectedId).toBe('c-1')
    await router.push(`/dashboards/${'b'.repeat(32)}`)
    await flushPromises()
    await router.push(`/dashboards/${ID}`)
    await flushPromises()
    expect(clusters.selectedId).toBe('c-2')
  })

  it('keeps the cluster of the top bar with no saved cluster, or one that is not listed', async () => {
    const clusters = useClusterStore()
    Object.assign(clusters, { clusters: TWO, selectedId: 'c-1', loaded: true })
    const warn = vi.spyOn(logger, 'warn')
    savedOn(null)
    await mountView()
    expect(clusters.selectedId).toBe('c-1')
    expect(warn).not.toHaveBeenCalled()
    savedOn('c-gone')
    await mountView()
    expect(clusters.selectedId).toBe('c-1')
    expect(warn.mock.calls).toEqual([
      ['dashboard_cluster_unknown', { dashboard_id: DOC.dashboard_id, cluster_id: 'c-gone' }],
    ])
    warn.mockRestore()
  })
})
