/**
 * Edit mode of a dashboard (issue 440, S8a). The rules in `dashboards/edit.ts` are pure, so they
 * are tested as units: who may change a dashboard (D3), when two layouts are the same, what a
 * panel's settings do to its place, and what a refused save says. The view is mounted with the
 * fake gridstack of `helpers/fakeGridstack.ts`, so a test can move a panel the way a drop does
 * and read what the page then asks gridstack and the backend to do.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

vi.mock('gridstack', () => import('./helpers/fakeGridstack'))

const Probe = defineComponent({
  props: ['scanner', 'pageSize'],
  setup: (props) => () => h('div', { class: 'probe', 'data-props': JSON.stringify(props) }),
})
vi.mock('@/dashboards/catalog', () => {
  // built on first use: the stub component is not defined yet when this factory runs
  const panels = (): Record<string, unknown> => ({
    'findings-summary': {
      id: 'findings-summary',
      name: 'Findings summary',
      line: 'one line',
      component: Probe,
      heights: { short: 7 },
      usesScanner: true,
      framed: false,
      takesFilters: true,
      props: (ctx: { scanner: string }) => ({ scanner: ctx.scanner }),
    },
    'top-components': {
      id: 'top-components',
      name: 'Top components',
      line: 'The packages with the most vulnerabilities.',
      component: Probe,
      heights: { short: 13, tall: 26 },
      usesScanner: true,
      framed: false,
      props: (ctx: { scanner: string; height: string }) => ({
        scanner: ctx.scanner,
        pageSize: ctx.height === 'tall' ? 25 : 10,
      }),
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
    // the panel with audit filters (issue 1063); no test of the three above reads this entry
    'triage-activity': {
      id: 'triage-activity',
      name: 'Triage activity',
      line: 'Triage changes that people made in the time range.',
      component: Probe,
      heights: { short: 5 },
      usesScanner: false,
      framed: false,
      takesFilters: false,
      takesAuditFilters: true,
      props: () => ({}),
    },
    'triage-progress': {
      id: 'triage-progress',
      name: 'Triage progress',
      line: 'For each severity, how many findings people have triaged.',
      component: Probe,
      heights: { short: 10 },
      usesScanner: false,
      framed: true,
      props: () => ({}),
    },
  })
  return {
    panelById: (id: string) => panels()[id],
    heightsOf: (p: { heights: Record<string, number> }) => Object.keys(p.heights),
  }
})
vi.mock('@/api/generated', () => ({
  getDashboardApiV1DashboardsDashboardIdGet: vi.fn<(...args: unknown[]) => Promise<unknown>>(),
  updateDashboardApiV1DashboardsDashboardIdPatch: vi.fn<(...args: unknown[]) => Promise<unknown>>(),
  // the counts of the Add filter menu in the panel settings (issue 999)
  facetFindingsApiV1FindingsFacetsGet: vi.fn<(...args: unknown[]) => Promise<unknown>>(),
  // the counts of the audit Filters of Triage activity (issue 1063)
  auditFacetsApiV1AuditFacetsGet: vi.fn<(...args: unknown[]) => Promise<unknown>>(),
}))
vi.mock('@/api/client', () => ({ client: {} }))

import type { DashboardPanel } from '@/api/generated'
import {
  auditFacetsApiV1AuditFacetsGet,
  facetFindingsApiV1FindingsFacetsGet,
  getDashboardApiV1DashboardsDashboardIdGet,
  updateDashboardApiV1DashboardsDashboardIdPatch,
} from '@/api/generated'
import {
  editRefusal,
  fromDraft,
  NO_EDIT_NOTE,
  NO_EDIT_ROLE_NOTE,
  sameLayout,
  saveFailureCopy,
  withPlaces,
  withSettings,
  type DraftPanel,
} from '@/dashboards/edit'
import { logger } from '@/lib/logger'
import { useAuthStore } from '@/stores/auth'
import { useClusterStore } from '@/stores/cluster'
import { useTimeTravelStore } from '@/stores/timeTravel'
import { useToastStore } from '@/stores/toast'
import DashboardView from '@/views/DashboardView.vue'

import { FakeResizeObserver, gs, resetGridstack, resize } from './helpers/fakeGridstack'

vi.stubGlobal('ResizeObserver', FakeResizeObserver)

const ID = 'b'.repeat(32)
const PANELS: DashboardPanel[] = [
  { panel: 'findings-summary', x: 0, y: 0, w: 2, h: 'short', scanner: 'dashboard' },
  { panel: 'top-components', x: 0, y: 7, w: 1, h: 'short', scanner: 'dashboard' },
  { panel: 'triage-progress', x: 1, y: 7, w: 1, h: 'short' },
]
const doc = (over: Record<string, unknown> = {}) => ({
  dashboard_id: ID,
  name: 'Weekly risk review',
  description: '',
  owner: 'lead',
  scanner: 'all',
  panels: PANELS,
  sharing: 'everyone',
  roles: [],
  updated_at: new Date().toISOString(),
  updated_by: 'lead',
  revision: 4,
  ...over,
})
const answer = (status: number, data?: unknown, error?: unknown) =>
  ({ data, error, request: {}, response: { ok: status < 300, status } }) as never

function signIn(username: string, capabilities: string[]) {
  useAuthStore().user = { username, role: 'x', capabilities, must_change: false }
}

async function settle() {
  await vi.dynamicImportSettled()
  await flushPromises()
}

async function mountView(query = '') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/dashboards/:id', component: DashboardView },
      { path: '/:any(.*)*', name: 'overview', component: { template: '<div />' } },
    ],
  })
  await router.push(`/dashboards/${ID}${query}`)
  const w = mount(DashboardView, { global: { plugins: [router, [PrimeVue, { unstyled: true }]] } })
  await settle()
  return { w, router }
}

/** a drop: gridstack moved these panels and tells the page */
async function drop(moves: Record<string, { x: number; y: number }>) {
  const moved = gs.nodes.filter((n) => moves[n.el.getAttribute('data-panel')!])
  for (const n of moved) Object.assign(n, moves[n.el.getAttribute('data-panel')!])
  gs.onChange!({}, moved)
  await flushPromises()
}

const button = (w: ReturnType<typeof mount>, text: string) => w.findAll('button').find((b) => b.text() === text)!
const patchBody = () => vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mock.calls.at(-1)![0] as never as {
  body: { revision: number; panels?: DashboardPanel[] }
}

describe('who may change a dashboard (D3)', () => {
  const can = (caps: string[]) => (c: string) => caps.includes('*') || caps.includes(c)
  it('needs can_edit_dashboards, and another user dashboard also needs can_manage_settings', () => {
    expect(editRefusal('lead', can(['can_edit_dashboards']), 'lead')).toBeNull()
    expect(editRefusal('ana', can(['can_edit_dashboards']), 'lead')).toBe(NO_EDIT_NOTE)
    expect(editRefusal('ana', can(['can_edit_dashboards', 'can_manage_settings']), 'lead')).toBeNull()
    expect(editRefusal('admin', can(['*']), 'lead')).toBeNull()
    // an owner whose role lost the capability cannot change their own dashboard either
    expect(editRefusal('lead', can([]), 'lead')).toBe(NO_EDIT_ROLE_NOTE)
    expect(editRefusal(undefined, can([]), 'lead')).toBe(NO_EDIT_ROLE_NOTE)
  })
})

describe('the edit rules', () => {
  it('two layouts are the same in any order, and differ on any field of any panel', () => {
    expect(sameLayout(PANELS, [...PANELS].reverse())).toBe(true)
    expect(sameLayout(PANELS, PANELS.slice(1))).toBe(false)
    for (const change of [{ x: 1 }, { w: 2 }, { h: 'tall' }, { scanner: 'grype' }] as const) {
      expect(sameLayout(PANELS, [{ ...PANELS[1]!, ...change }, PANELS[0]!, PANELS[2]!])).toBe(false)
    }
  })

  it('a new y is a change only when it changes the reading order (issue 1045)', () => {
    // the rows that edit mode measures move the panels up or down, in the same order
    const measured = [PANELS[0]!, { ...PANELS[1]!, y: 5 }, { ...PANELS[2]!, y: 5 }]
    expect(sameLayout(PANELS, measured)).toBe(true)
    // a Half panel above the Full one, or two panels of one column the other way round
    expect(sameLayout(PANELS, [{ ...PANELS[0]!, y: 20 }, PANELS[1]!, PANELS[2]!])).toBe(false)
    const column = [...PANELS, { panel: 'triage-progress', x: 0, y: 20, w: 1, h: 'short' } as const]
    expect(sameLayout(column, [column[0]!, { ...column[1]!, y: 30 }, column[2]!, column[3]!])).toBe(false)
  })

  it('a full-width panel moves to the left edge, a half one keeps its column', () => {
    const p: DraftPanel = { ...PANELS[2]!, key: 'k' }
    expect(withSettings(p, { w: 2, h: 'short', scanner: null })).toMatchObject({ x: 0, w: 2 })
    expect(withSettings(p, { w: 1, h: 'short', scanner: null })).toMatchObject({ x: 1, w: 1 })
    // a panel with no scanner data gets no scanner key
    expect('scanner' in withSettings(p, { w: 1, h: 'short', scanner: null })).toBe(false)
    expect(withSettings({ ...PANELS[1]!, key: 'k' }, { w: 1, h: 'tall', scanner: 'trivy' })).toMatchObject({
      h: 'tall',
      scanner: 'trivy',
    })
  })

  it('a change of filters is a change; the stored default and the days of New in range are not (issue 999)', () => {
    const at = (filters?: Record<string, unknown>) => [{ ...PANELS[0]!, ...(filters ? { filters } : {}) }, PANELS[1]!, PANELS[2]!]
    expect(sameLayout(at(), at({ kev: true }))).toBe(false)
    expect(sameLayout(at({ severity: ['critical'] }), at({ severity: ['high'] }))).toBe(false)
    // the backend stores present: true with each preset; a panel applied again without it is the same
    expect(sameLayout(at({ present: true, kev: true }), at({ kev: true }))).toBe(true)
    expect(sameLayout(at({ present: true }), at())).toBe(true)
    // the panel reads New in range with the range of the dashboard, so the stored days do not count
    expect(sameLayout(at({ new_within_days: 7 }), at({ new_within_days: 30 }))).toBe(true)
    expect(sameLayout(at({ kev: true, fixable: true }), at({ fixable: true, kev: true }))).toBe(true)
  })

  it('the settings set or clear the filters, and leave them when they carry none', () => {
    const p: DraftPanel = { ...PANELS[0]!, key: 'k', filters: { kev: true } }
    const s = { w: 2, h: 'short', scanner: null } as const
    expect(withSettings(p, { ...s, filters: { fixable: true } }).filters).toEqual({ fixable: true })
    expect('filters' in withSettings(p, { ...s, filters: null })).toBe(false)
    expect(withSettings(p, s).filters).toEqual({ kev: true })
  })

  it('a change of the audit filters is a change, and the settings set or clear them (issue 1063)', () => {
    // the catalog mock of this spec has no triage-activity, and placePanels drops a panel it does
    // not know: the rule reads audit_filters on any panel, so the test sets them on one it knows
    const at = (audit_filters?: Record<string, unknown>) => [PANELS[0]!, PANELS[1]!, { ...PANELS[2]!, ...(audit_filters ? { audit_filters } : {}) }]
    expect(sameLayout(at(), at({ action: ['resolve'] }))).toBe(false)
    expect(sameLayout(at({ action: ['resolve'] }), at({ action: ['note'] }))).toBe(false)
    expect(sameLayout(at({ action: ['resolve'], actor: ['ana'] }), at({ actor: ['ana'], action: ['resolve'] }))).toBe(true)

    const p: DraftPanel = { ...PANELS[2]!, key: 'k', audit_filters: { action: ['resolve'] } }
    const s = { w: 2, h: 'short', scanner: null } as const
    expect(withSettings(p, { ...s, auditFilters: { actor: ['ana'] } }).audit_filters).toEqual({ actor: ['ana'] })
    expect('audit_filters' in withSettings(p, { ...s, auditFilters: null })).toBe(false)
    expect(withSettings(p, s).audit_filters).toEqual({ action: ['resolve'] })
  })

  it('places go to the panels by key, and an unknown key changes nothing', () => {
    const draft: DraftPanel[] = PANELS.map((p, i) => ({ ...p, key: `k${i}` }))
    const out = withPlaces(draft, [
      { key: 'k2', x: 0, y: 20, rows: 12 },
      { key: 'gone', x: 1, y: 1, rows: 3 },
    ])
    expect(out.map((p) => [p.x, p.y, p.rows])).toEqual([
      [0, 0, undefined],
      [0, 7, undefined],
      [0, 20, 12],
    ])
    // the rows are the grid's, not a stored field (issue 1090)
    expect(fromDraft(out).some((p) => 'rows' in p)).toBe(false)
  })

  it('each refused save says why, and a lost answer does not say that nothing changed', () => {
    const statuses = [403, 404, 409, 422, 429, 500, 0]
    const copy = statuses.map((s) => saveFailureCopy(s, false))
    expect(new Set([...copy, saveFailureCopy(0, true)]).size).toBe(statuses.length + 1)
    expect(saveFailureCopy(409, false)).toMatch(/changed this dashboard after you opened it/)
    expect(saveFailureCopy(0, false)).not.toMatch(/did not save/)
    expect(saveFailureCopy(504, false)).toBe(saveFailureCopy(0, false))
    expect(saveFailureCopy(503, true)).toMatch(/read-only/)
  })
})

describe('edit mode', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useClusterStore().selectedId = 'c1'
    signIn('lead', ['can_edit_dashboards'])
    resetGridstack()
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc()))
    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockImplementation(async (opts) => {
      const body = (opts as { body: { panels?: DashboardPanel[] } }).body
      return answer(200, doc({ revision: 5, ...(body.panels ? { panels: body.panels } : {}) }))
    })
  })
  afterEach(() => vi.clearAllMocks())

  it('the read page loads no gridstack; Edit dashboard opens edit mode with the settings of Q5', async () => {
    const { w, router } = await mountView()
    expect(gs.inits).toEqual([])
    expect(w.find('.grid-stack').exists()).toBe(false)

    await button(w, 'Edit dashboard').trigger('click')
    await settle()
    expect(router.currentRoute.value.query.edit).toBe('1')
    expect(w.find('h1').text()).toBe('Editing Weekly risk review')
    expect(gs.inits).toEqual([
      expect.objectContaining({
        column: 2,
        cellHeight: 40,
        margin: 15,
        mode: 'top',
        disableResize: true,
        animate: false,
        draggable: { handle: '.dash-move', cancel: 'input,textarea,select,option' },
      }),
    ])
    // each panel has its Move tab, its settings and its remove button at rest
    expect(w.findAll('.dash-move').map((b) => b.attributes('aria-label'))).toEqual([
      'Move Findings summary',
      'Move Top components',
      'Move Triage progress',
    ])
    expect(w.findAll('[aria-label^="Settings of"]')).toHaveLength(3)
    expect(w.findAll('[aria-label^="Delete"]')).toHaveLength(3)
  })

  it('gridstack is imported only by the edit grid, which the page loads on demand', () => {
    const src = (p: string) => readFileSync(resolve(process.cwd(), 'src', p), 'utf8')
    expect(src('views/DashboardView.vue')).not.toMatch(/from 'gridstack'/)
    expect(src('views/DashboardView.vue')).toMatch(/import\('@\/components\/dashboards\/DashboardEditGrid\.vue'\)/)
    expect(src('views/DashboardView.vue')).not.toMatch(/^import DashboardEditGrid/m)
    expect(src('components/dashboards/DashboardEditGrid.vue')).toMatch(/from 'gridstack'/)
  })

  it('a user who cannot change the dashboard gets Edit off, with the reason next to it', async () => {
    signIn('ana', ['can_edit_dashboards'])
    const { w } = await mountView('?edit=1')
    const edit = button(w, 'Edit dashboard')
    expect(edit.attributes('disabled')).toBeDefined()
    expect(edit.attributes('aria-describedby')).toBe('no-edit-note')
    expect(w.find('#no-edit-note').text()).toBe(NO_EDIT_NOTE)
    // ?edit=1 in a link does not open edit mode for them
    expect(gs.inits).toEqual([])
    expect(w.find('h1').text()).toBe('Weekly risk review')
  })

  it('a panel with filters shows its filters button in edit mode, and a move keeps the filters (issue 999)', async () => {
    const filters = { present: true, exclude_namespace: ['kube-system'] }
    const panels = [{ ...PANELS[0]!, filters }, PANELS[1]!, PANELS[2]!]
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc({ panels })))
    const { w } = await mountView('?edit=1')
    const tools = w.findAll('.dash-tools')
    expect(tools[0]!.find('[aria-label="1 filter on Findings summary"]').exists()).toBe(true)
    expect(w.findAll('[aria-label$="filter on Findings summary"], [aria-label*="filters on"]')).toHaveLength(1)

    await drop({ 'triage-progress': { x: 0, y: 20 } })
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.panels).toContainEqual(expect.objectContaining({ panel: 'findings-summary', filters }))
  })

  it('a save keeps the cluster that the user picked after the open (issue 1409)', async () => {
    const saved = { cluster_id: 'c2' }
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc(saved)))
    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockResolvedValue(answer(200, doc({ ...saved, revision: 5 })))
    const clusters = useClusterStore()
    const list = [
      { cluster_id: 'c1', cluster_name: 'alpha' },
      { cluster_id: 'c2', cluster_name: 'beta' },
    ]
    Object.assign(clusters, { clusters: list, loaded: true })
    const { w } = await mountView('?edit=1')
    expect(clusters.selectedId).toBe('c2')
    clusters.select('c1')
    await drop({ 'triage-progress': { x: 0, y: 20 } })
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(updateDashboardApiV1DashboardsDashboardIdPatch).toHaveBeenCalledOnce()
    expect(clusters.selectedId).toBe('c1')
  })

  it('a drop makes the layout unsaved; a save sends the revision and the new panels', async () => {
    const { w } = await mountView('?edit=1')
    expect(w.find('.save-msg').text()).toBe('All changes saved')
    expect(button(w, 'Save changes').attributes('disabled')).toBeDefined()
    expect(button(w, 'Exit edit').attributes('disabled')).toBeUndefined()

    await drop({ 'triage-progress': { x: 0, y: 20 } })
    expect(w.find('.save-msg').text()).toBe('You have unsaved changes')
    // the save bar is the way out of unsaved changes
    expect(button(w, 'Exit edit').attributes('disabled')).toBeDefined()

    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.revision).toBe(4)
    expect(patchBody().body.panels).toContainEqual({ panel: 'triage-progress', x: 0, y: 20, w: 1, h: 'short' })
    expect(patchBody().body.panels).toHaveLength(3)
    expect(w.find('.save-msg').text()).toBe('All changes saved')
    expect(useToastStore().toasts.map((t) => t.message)).toEqual(['Dashboard saved.'])

    // the next save sends the revision the last save answered with
    await drop({ 'triage-progress': { x: 1, y: 7 } })
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.revision).toBe(5)
  })

  it('a move made while a save runs stays unsaved, and the next save sends it', async () => {
    let answerSave!: () => void
    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockImplementationOnce(
      (opts) =>
        new Promise((done) => {
          const body = (opts as { body: { panels: DashboardPanel[] } }).body
          answerSave = () => done(answer(200, doc({ revision: 5, panels: body.panels })))
        }) as never,
    )
    const { w } = await mountView('?edit=1')
    await drop({ 'triage-progress': { x: 0, y: 20 } })
    await button(w, 'Save changes').trigger('click')
    await drop({ 'top-components': { x: 1, y: 27 } })
    answerSave()
    await flushPromises()
    expect(w.find('.save-msg').text()).toBe('You have unsaved changes')
    expect(button(w, 'Exit edit').attributes('disabled')).toBeDefined()

    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.revision).toBe(5)
    expect(patchBody().body.panels).toContainEqual({
      panel: 'top-components',
      x: 1,
      y: 27,
      w: 1,
      h: 'short',
      scanner: 'dashboard',
    })
  })

  it('a save that answers after the user went to another dashboard changes nothing on the page', async () => {
    const other = 'c'.repeat(32)
    let answerSave!: () => void
    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockImplementationOnce(
      () => new Promise((done) => (answerSave = () => done(answer(200, doc({ revision: 5 }))))) as never,
    )
    const { w, router } = await mountView('?edit=1')
    await drop({ 'triage-progress': { x: 0, y: 20 } })
    await button(w, 'Save changes').trigger('click')
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
      answer(200, doc({ dashboard_id: other, name: 'Another board' })),
    )
    await router.push(`/dashboards/${other}`)
    await settle()
    answerSave()
    await flushPromises()
    expect(w.find('h1').text()).toBe('Another board')
    expect(w.find('[role="alert"]').exists()).toBe(false)
    // the toast store is the app's, so the saved message is still true on the next page
    expect(useToastStore().toasts.map((t) => t.message)).toEqual(['Dashboard saved.'])
  })

  it('a save refused after the user went to another dashboard is still logged', async () => {
    const warned = vi.spyOn(logger, 'warn').mockImplementation(() => {})
    let answerSave!: () => void
    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockImplementationOnce(
      () => new Promise((done) => (answerSave = () => done(answer(409)))) as never,
    )
    const { w, router } = await mountView('?edit=1')
    await drop({ 'triage-progress': { x: 0, y: 20 } })
    await button(w, 'Save changes').trigger('click')
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
      answer(200, doc({ dashboard_id: 'c'.repeat(32), name: 'Another board' })),
    )
    await router.push(`/dashboards/${'c'.repeat(32)}`)
    await settle()
    answerSave()
    await flushPromises()
    expect(warned).toHaveBeenCalledWith('dashboard_save_failed', { status: 409 })
    expect(w.find('[role="alert"]').exists()).toBe(false)
    warned.mockRestore()
  })

  it('the places top mode gives as the grid starts are not a change', async () => {
    gs.compact = (nodes) => nodes.map((n) => (n.el.getAttribute('data-panel') === 'triage-progress' ? { ...n, y: 7 } : n))
    vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
      answer(200, doc({ panels: [PANELS[0], PANELS[1], { ...PANELS[2], y: 30 }] })),
    )
    const { w } = await mountView('?edit=1')
    expect(w.find('.save-msg').text()).toBe('All changes saved')
    // a move after it sends the panels where the user sees them
    await drop({ 'top-components': { x: 1, y: 7 }, 'triage-progress': { x: 0, y: 7 } })
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.panels).toContainEqual({ panel: 'triage-progress', x: 0, y: 7, w: 1, h: 'short' })
  })

  it('each panel takes the whole rows its content needs, and those rows are not a change', async () => {
    const { w } = await mountView('?edit=1')
    const fits = w.findAll('.dash-fit')
    expect(fits).toHaveLength(3)
    expect(fits.every((f) => gs.observed.has(f.element))).toBe(true)
    const id = (panel: string) => w.find(`[data-panel="${panel}"]`).attributes('gs-id')

    // 2 x 15 px of margin around the content, in rows of 40 px
    resize(fits[0]!.element, 170)
    resize(fits[1]!.element, 339)
    // the same rows again: nothing to change
    resize(fits[2]!.element, 370)
    expect(gs.updates).toEqual([
      { id: id('findings-summary'), opts: { h: 5 } },
      { id: id('top-components'), opts: { h: 10 } },
    ])
    // top mode moves the two Half panels up under the shorter summary
    await drop({ 'top-components': { x: 0, y: 5 }, 'triage-progress': { x: 1, y: 5 } })
    expect(w.find('.save-msg').text()).toBe('All changes saved')
    expect(button(w, 'Exit edit').attributes('disabled')).toBeUndefined()
  })

  it('the page stops measuring a removed panel, and every panel when edit mode closes', async () => {
    const { w } = await mountView('?edit=1')
    const fit = w.find('[data-panel="triage-progress"] .dash-fit').element
    await w.find('[aria-label="Delete Triage progress"]').trigger('click')
    await flushPromises()
    expect(gs.observed.has(fit)).toBe(false)
    expect(gs.observed.size).toBe(2)
    await button(w, 'Discard').trigger('click')
    await settle()
    expect(gs.disconnected).toBe(1)
    expect(gs.observed.size).toBe(3)
    await button(w, 'Exit edit').trigger('click')
    await settle()
    expect(gs.disconnected).toBe(2)
    expect(gs.observed.size).toBe(0)
  })

  it('panel settings change the draft and gridstack: the height, the width and the scanner', async () => {
    const { w } = await mountView('?edit=1')
    await w.find('[aria-label="Settings of Top components"]').trigger('click')
    await flushPromises()
    const panel = w.find('[role="dialog"]')
    expect(panel.attributes('aria-label')).toBe('Panel settings: Top components')
    // the popover sits next to the panel, which keeps the coral selection while it is open
    expect(w.find('[data-panel="top-components"]').classes()).toContain('dash-item-on')
    expect(w.findAll('.dash-item-on')).toHaveLength(1)
    const pick = (text: string) => panel.findAll('button').find((b) => b.text() === text)!.trigger('click')
    await pick('Tall')
    await pick('Full')
    await pick('grype')
    expect(panel.text()).toContain('The panel always shows grype.')
    await button(w, 'Apply').trigger('click')
    await flushPromises()
    expect(w.find('[role="dialog"]').exists()).toBe(false)
    expect(w.findAll('.dash-item-on')).toHaveLength(0)
    const id = w.find('[data-panel="top-components"]').attributes('gs-id')
    // the content sets the height: the catalog rows of Tall do not go to gridstack
    expect(gs.updates).toEqual([{ id, opts: { x: 0, w: 2 } }])
    // the panel reads its new rows and its pinned scanner at once
    expect(JSON.parse(w.find('[data-panel="top-components"] .probe').attributes('data-props')!)).toEqual({
      scanner: 'grype',
      pageSize: 25,
    })

    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.panels).toContainEqual({
      panel: 'top-components',
      x: 0,
      y: 7,
      w: 2,
      h: 'tall',
      scanner: 'grype',
    })
  })

  it('a panel with one height and no scanner data shows only the width', async () => {
    const { w } = await mountView('?edit=1')
    await w.find('[aria-label="Settings of Triage progress"]').trigger('click')
    await flushPromises()
    const labels = w.findAll('[role="dialog"] .ui-fld-label').map((l) => l.text())
    expect(labels).toEqual(['Width'])
    await button(w, 'Cancel').trigger('click')
    await flushPromises()
    expect(w.find('[role="dialog"]').exists()).toBe(false)
    expect(w.find('.save-msg').text()).toBe('All changes saved')
  })

  describe('the Filters field of the panel settings (issue 999)', () => {
    const FACETS = {
      severity: [{ key: 'critical', count: 3, by_scanner: { trivy: 3 } }],
      namespaces: [{ key: 'kube-system', count: 9, by_scanner: { trivy: 9 } }],
    }
    beforeEach(() => {
      vi.mocked(facetFindingsApiV1FindingsFacetsGet).mockResolvedValue(answer(200, { facets: FACETS }))
    })

    async function openSettings(w: ReturnType<typeof mount>, name: string) {
      await w.find(`[aria-label="Settings of ${name}"]`).trigger('click')
      await flushPromises()
      return w.find('[role="dialog"]')
    }
    const labels = (w: ReturnType<typeof mount>) => w.findAll('[role="dialog"] .ui-fld-label').map((l) => l.text())

    it('sets the filters of a panel: Apply makes the draft unsaved, and Save sends them', async () => {
      const { w } = await mountView('?edit=1')
      const pop = await openSettings(w, 'Findings summary')
      expect(labels(w)).toContain('Filters')
      // the menu opens above the bar, and its counts are of the dashboard cluster
      await pop.find('.add-filter').trigger('click')
      expect(pop.find('.filter-menu').classes()).toContain('dd-menu--up')
      const fields = pop.findAll('.filter-field').map((b) => b.text())
      expect(fields).not.toContain('Scanner')
      await pop.findAll('.filter-field').find((b) => b.text().includes('Severity'))!.trigger('click')
      await pop.find('.facet-row').trigger('click')
      await flushPromises()
      expect(vi.mocked(facetFindingsApiV1FindingsFacetsGet).mock.calls.at(-1)![0]).toMatchObject({
        query: { cluster_id: 'c1', severity: ['critical'] },
      })
      expect(w.find('.save-msg').text()).toBe('All changes saved')

      await button(w, 'Apply').trigger('click')
      await flushPromises()
      expect(w.find('.save-msg').text()).toBe('You have unsaved changes')
      await button(w, 'Save changes').trigger('click')
      await flushPromises()
      expect(patchBody().body.panels![0]).toMatchObject({ panel: 'findings-summary', filters: { severity: ['critical'] } })
    })

    it('the menu counts with the scanner that the panel reads, as the panel counts', async () => {
      vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc({ scanner: 'grype' })))
      const { w } = await mountView('?edit=1')
      const lastQuery = () => vi.mocked(facetFindingsApiV1FindingsFacetsGet).mock.calls.at(-1)![0].query
      const pop = await openSettings(w, 'Findings summary')
      expect(lastQuery()).toMatchObject({ cluster_id: 'c1', scanner: 'grype' })
      await pop.findAll('button').find((b) => b.text() === 'trivy')!.trigger('click')
      await flushPromises()
      expect(lastQuery()).toMatchObject({ scanner: 'trivy' })
    })

    it('a Namespace list at the top 32 asks for the typed text with the scanner of the panel (issue 1064)', async () => {
      const top = Array.from({ length: 32 }, (_, i) => ({ key: `ns-${i}`, count: 40 - i, by_scanner: { grype: 40 - i } }))
      vi.mocked(facetFindingsApiV1FindingsFacetsGet).mockImplementation(async (opts) =>
        answer(200, (opts as { query: { contains?: string } }).query.contains
          ? { facets: { namespaces: [{ key: 'payments-eu-7', count: 2, by_scanner: { grype: 2 } }] }, more: false }
          : { facets: { ...FACETS, namespaces: top } }),
      )
      vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc({ scanner: 'grype' })))
      const { w } = await mountView('?edit=1')
      const pop = await openSettings(w, 'Findings summary')
      await pop.find('.add-filter').trigger('click')
      await pop.findAll('.filter-field').find((b) => b.text().includes('Namespace'))!.trigger('click')
      await pop.find('.filter-vsearch input').setValue('pay')
      await new Promise((r) => setTimeout(r, 300)) // the pause before a search
      await flushPromises()
      const query = vi.mocked(facetFindingsApiV1FindingsFacetsGet).mock.calls.at(-1)![0].query as Record<string, unknown>
      // the Findings rule for the menu: its own counts, with the panel's scanner and no all_filters
      expect(query).toMatchObject({ cluster_id: 'c1', scanner: 'grype', fields: ['namespaces'], contains: 'pay' })
      expect(query).not.toHaveProperty('all_filters')
      expect(pop.findAll('.facet-row .facet-label').map((r) => r.text())).toEqual(['payments-eu-7'])
    })

    it('shows the stored filters, and Apply with no change is no change', async () => {
      const panels = [{ ...PANELS[0]!, filters: { present: true, exclude_namespace: ['kube-system'] } }, PANELS[1]!, PANELS[2]!]
      vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc({ panels })))
      const { w } = await mountView('?edit=1')
      const pop = await openSettings(w, 'Findings summary')
      expect(pop.find('.fpill').text()).toContain('Namespace')
      await button(w, 'Apply').trigger('click')
      await flushPromises()
      expect(w.find('.save-msg').text()).toBe('All changes saved')
    })

    it('Clear all and Apply take the filters off the panel, and Save sends it without them', async () => {
      const panels = [{ ...PANELS[0]!, filters: { present: true, exclude_namespace: ['kube-system'] } }, PANELS[1]!, PANELS[2]!]
      vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc({ panels })))
      const { w } = await mountView('?edit=1')
      const pop = await openSettings(w, 'Findings summary')
      await pop.find('.clear-all').trigger('click')
      await button(w, 'Apply').trigger('click')
      await flushPromises()
      expect(w.find('.save-msg').text()).toBe('You have unsaved changes')
      await button(w, 'Save changes').trigger('click')
      await flushPromises()
      expect(patchBody().body.panels![0]).not.toHaveProperty('filters')
    })

    describe('the audit Filters of Triage activity (issue 1063)', () => {
      const TRIAGE = { panel: 'triage-activity', x: 0, y: 20, w: 2, h: 'short' } as const
      const withTriage = (over: Record<string, unknown> = {}) => doc({ panels: [...PANELS, { ...TRIAGE, ...over }] })
      beforeEach(() => {
        vi.mocked(auditFacetsApiV1AuditFacetsGet).mockResolvedValue(
          answer(200, { facets: { action: [{ key: 'risk_accept', count: 4 }], actor: [{ key: 'ana', count: 2 }] } }),
        )
      })

      it('takes Action and User, lists only the triage actions, and counts from the Audit log', async () => {
        vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, withTriage()))
        const { w } = await mountView('?edit=1')
        const pop = await openSettings(w, 'Triage activity')
        expect(labels(w)).toContain('Filters')
        expect(vi.mocked(auditFacetsApiV1AuditFacetsGet).mock.calls.at(-1)![0]).toMatchObject({
          query: { cluster_id: 'c1', entity_type: ['finding', 'decision'] },
        })
        expect(vi.mocked(facetFindingsApiV1FindingsFacetsGet)).not.toHaveBeenCalled()
        await pop.find('.add-filter').trigger('click')
        expect(pop.findAll('.filter-field').map((b) => b.text().replace(/\d+$/, '').trim())).toEqual(['Action', 'User'])
        await pop.findAll('.filter-field').find((b) => b.text().includes('Action'))!.trigger('click')
        const rows = pop.findAll('.facet-row .facet-label').map((r) => r.text())
        expect(rows).toContain('Risk accepted')
        expect(rows).toHaveLength(10)
        expect(rows).not.toContain('Login')
        await pop.findAll('.facet-row').find((r) => r.text().includes('Risk accepted'))!.trigger('click')
        await flushPromises()
        expect(vi.mocked(auditFacetsApiV1AuditFacetsGet).mock.calls.at(-1)![0]).toMatchObject({
          query: { entity_type: ['finding', 'decision'], action: ['risk_accept'] },
        })

        await button(w, 'Apply').trigger('click')
        await flushPromises()
        expect(w.find('.save-msg').text()).toBe('You have unsaved changes')
        await button(w, 'Save changes').trigger('click')
        await flushPromises()
        const saved = patchBody().body.panels!.find((p) => p.panel === 'triage-activity')!
        expect(saved).toMatchObject({ audit_filters: { action: ['risk_accept'] } })
        expect(saved).not.toHaveProperty('filters')
      })

      it('counts the menu at the T of the time picker', async () => {
        useTimeTravelStore().t = '2026-10-01T00:00:00Z'
        vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, withTriage()))
        const { w } = await mountView('?edit=1')
        await openSettings(w, 'Triage activity')
        expect(vi.mocked(auditFacetsApiV1AuditFacetsGet).mock.calls.at(-1)![0]).toMatchObject({
          query: { cluster_id: 'c1', as_of: '2026-10-01T00:00:00Z' },
        })
      })

      it('the filters button of Scan ingest says scans in edit mode (issue 1293)', async () => {
        const scan = { panel: 'scan-ingest', x: 0, y: 20, w: 2, h: 'short', filters: { present: true, namespace: ['shop'] } }
        vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(answer(200, doc({ panels: [...PANELS, scan] })))
        const { w } = await mountView('?edit=1')
        await w.find('[aria-label="1 filter on Scan ingest"]').trigger('click')
        await flushPromises()
        expect(w.find('.pf-intro').text()).toBe('The numbers of this panel count only these images.')
      })

      it('shows the filters button of the panel in edit mode', async () => {
        vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
          answer(200, withTriage({ audit_filters: { action: ['resolve'], actor: ['ana'] } })),
        )
        const { w } = await mountView('?edit=1')
        expect(w.find('[aria-label="2 filters on Triage activity"]').exists()).toBe(true)
      })

      it('shows the stored audit filters, and Apply with no change is no change', async () => {
        vi.mocked(getDashboardApiV1DashboardsDashboardIdGet).mockResolvedValue(
          answer(200, withTriage({ audit_filters: { exclude_actor: ['bot'] } })),
        )
        const { w } = await mountView('?edit=1')
        const pop = await openSettings(w, 'Triage activity')
        expect(pop.find('.fpill').text()).toContain('User')
        await button(w, 'Apply').trigger('click')
        await flushPromises()
        expect(w.find('.save-msg').text()).toBe('All changes saved')
      })
    })

    it('a panel that takes no filters has no Filters field', async () => {
      const { w } = await mountView('?edit=1')
      await openSettings(w, 'Top components')
      expect(labels(w)).not.toContain('Filters')
      expect(vi.mocked(facetFindingsApiV1FindingsFacetsGet)).not.toHaveBeenCalled()
    })

    it('an Escape in the Add filter menu closes the menu and keeps the settings open', async () => {
      const { w } = await mountView('?edit=1')
      const pop = await openSettings(w, 'Findings summary')
      await pop.find('.add-filter').trigger('click')
      await pop.find('.add-filter').trigger('keydown', { key: 'Escape' })
      await flushPromises()
      expect(w.find('[role="dialog"]').exists()).toBe(true)
      expect(w.find('.filter-menu').exists()).toBe(false)
    })
  })

  it('remove takes the panel out of gridstack and of the save', async () => {
    const { w } = await mountView('?edit=1')
    const id = w.find('[data-panel="triage-progress"]').attributes('gs-id')
    await w.find('[aria-label="Delete Triage progress"]').trigger('click')
    await flushPromises()
    expect(gs.removed).toEqual([id])
    expect(w.find('[data-panel="triage-progress"]').exists()).toBe(false)
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(patchBody().body.panels!.map((p) => p.panel)).toEqual(['findings-summary', 'top-components'])
  })

  it('discard starts gridstack again from the saved panels', async () => {
    const { w } = await mountView('?edit=1')
    await w.find('[aria-label="Delete Triage progress"]').trigger('click')
    await drop({ 'top-components': { x: 1, y: 7 } })
    await button(w, 'Discard').trigger('click')
    await settle()
    expect(gs.destroyed).toBe(1)
    expect(gs.inits).toHaveLength(2)
    expect(w.findAll('.grid-stack-item').map((i) => i.attributes('data-panel'))).toEqual(PANELS.map((p) => p.panel))
    expect(w.find('[data-panel="top-components"]').attributes('gs-x')).toBe('0')
    expect(w.find('.save-msg').text()).toBe('All changes saved')
  })

  it('a refused save keeps the changes and says why next to the save bar', async () => {
    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockResolvedValue(answer(409))
    const { w } = await mountView('?edit=1')
    await drop({ 'triage-progress': { x: 0, y: 20 } })
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toBe(saveFailureCopy(409, false))
    expect(w.find('.save-msg').text()).toBe('You have unsaved changes')
    expect(useToastStore().toasts).toEqual([])

    vi.mocked(updateDashboardApiV1DashboardsDashboardIdPatch).mockResolvedValue(
      answer(503, undefined, { type: 'store-read-only' }),
    )
    await button(w, 'Save changes').trigger('click')
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toBe(saveFailureCopy(503, true))

    // a discard clears it
    await button(w, 'Discard').trigger('click')
    await settle()
    expect(w.find('[role="alert"]').exists()).toBe(false)
  })

  it('Exit edit leaves edit mode and shows the read grid again', async () => {
    const { w, router } = await mountView('?edit=1')
    await button(w, 'Exit edit').trigger('click')
    await settle()
    expect(router.currentRoute.value.query.edit).toBeUndefined()
    expect(gs.destroyed).toBe(1)
    expect(w.find('.grid-stack').exists()).toBe(false)
    expect(w.findAll('.dash-cell')).toHaveLength(3)
  })
})
