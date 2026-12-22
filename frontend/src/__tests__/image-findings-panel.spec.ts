/**
 * The findings table of the image page shows no +/- of a value cell (issue 1409, problem 1). The
 * page has no filters, so a +/- there would do nothing. The Findings screen keeps the +/-, because
 * its filters take `pickValue`.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

vi.mock('@/api/generated', async (importOriginal) => {
  const real = await importOriginal<Record<string, unknown>>()
  return Object.fromEntries(
    Object.entries(real).map(([name, value]) => [name, typeof value === 'function' ? vi.fn<() => Promise<unknown>>() : value]),
  )
})
vi.mock('@/api/client', () => ({ client: {} }))

import { searchFindingsApiV1FindingsGet } from '@/api/generated'
import ImageFindingsPanel from '@/components/images/ImageFindingsPanel.vue'
import { useClusterStore } from '@/stores/cluster'

const CLUSTER = 'c-k3d-0001'
const row = {
  finding_key: 'k-1',
  cve_id: 'CVE-2026-0001',
  scanner: 'trivy',
  severity: 'HIGH',
  severity_canonical: 'high',
  image_repo: 'docker.io/library/postgres',
  tag: '13.4',
  package_name: 'libssl3',
  installed_version: '3.0.2',
  fixed_version: '3.0.3',
  fixable: true,
  epss: null,
  kev: false,
  ptype: 'debian',
  state: 'open',
  overdue: false,
  due_at: null,
}

beforeEach(() => {
  setActivePinia(createPinia())
  const clusters = useClusterStore()
  clusters.clusters = [{ cluster_id: CLUSTER, cluster_name: 'k3d' }] as never
  clusters.selectedId = CLUSTER
  clusters.loaded = true
  vi.mocked(searchFindingsApiV1FindingsGet).mockReset()
  vi.mocked(searchFindingsApiV1FindingsGet).mockResolvedValue({
    data: { data: [row], total: { value: 1, relation: 'eq' }, next_cursor: null },
    request: {},
    response: { ok: true, status: 200 },
  } as never)
})

describe('the findings of the image page (issue 1409)', () => {
  it('shows the row with no +/- on any cell', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/:any(.*)*', name: 'finding', component: { template: '<div />' } }],
    })
    const w = mount(ImageFindingsPanel, {
      props: { digest: 'sha256:abc', scanner: 'trivy' },
      global: { plugins: [router, [PrimeVue, { unstyled: true }]] },
      attachTo: document.body,
    })
    await flushPromises()
    // the row is there, so the check below does not pass on an empty table
    expect(w.text()).toContain('CVE-2026-0001')
    expect(w.text()).toContain('libssl3')
    expect(w.find('.val-act-reveal').exists()).toBe(false)
    expect(w.find('.val-act-btn').exists()).toBe(false)
    w.unmount()
  })

  it('the Findings screen turns the +/- on, next to the filters that take them', () => {
    const src = readFileSync(resolve(__dirname, '../views/FindingsView.vue'), 'utf8')
    const table = src.slice(src.indexOf('<FindingsTable'), src.indexOf('/>', src.indexOf('<FindingsTable')))
    expect(table).toMatch(/\bvalue-actions\b/)
    expect(table).toContain('@pick-value="filters.pickValue"')
  })
})
