/**
 * The "N filters" button of a dashboard panel (issue 999, decision 2 C): the count, the popover
 * with the filters in words, its link to Findings, and its close by Escape and by a click outside.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import PanelFiltersButton from '@/components/dashboards/PanelFiltersButton.vue'
import PanelSettings from '@/components/dashboards/PanelSettings.vue'

const TWO = { present: true, exclude_namespace: ['kube-system'], kev: true }

function mountButton(props: Record<string, unknown>) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:any(.*)*', component: { template: '<div />' } }] })
  // the popover sits next to the panel, the element with data-panel
  const host = document.createElement('div')
  host.setAttribute('data-panel', 'findings-by-namespace')
  document.body.appendChild(host)
  const w = mount(PanelFiltersButton, {
    props: { panelName: 'Findings by namespace', filters: null, ...props } as never,
    attachTo: host,
    global: { plugins: [router] },
  })
  return { w, router }
}

const popover = () => document.body.querySelector('.pop')

afterEach(() => {
  document.body.innerHTML = ''
})

describe('the filters button of a panel', () => {
  it('shows no button for a panel with no filters', () => {
    for (const filters of [null, undefined, { present: true }]) {
      const { w } = mountButton({ filters })
      expect(w.find('button').exists()).toBe(false)
      w.unmount()
    }
  })

  it('counts the filters: 1 filter, 2 filters', () => {
    expect(mountButton({ filters: { present: true, kev: true } }).w.find('button').text()).toBe('1 filter')
    const { w } = mountButton({ filters: TWO })
    expect(w.find('button').text()).toBe('2 filters')
    expect(w.find('button').attributes('aria-label')).toBe('2 filters on Findings by namespace')
  })

  it('opens a popover with one line for each filter, and a second click closes it', async () => {
    const { w } = mountButton({ filters: TWO })
    const btn = w.find('button')
    expect(btn.attributes('aria-expanded')).toBe('false')
    await btn.trigger('click')
    await flushPromises()
    expect(btn.attributes('aria-expanded')).toBe('true')
    expect(popover()?.getAttribute('aria-label')).toBe('Panel filters: Findings by namespace')
    expect([...popover()!.querySelectorAll('.pf-item')].map((li) => li.textContent)).toEqual([
      'KEV',
      'Namespace is not kube-system',
    ])
    await btn.trigger('click')
    expect(popover()).toBeNull()
  })

  it('closes on Escape and on a click outside', async () => {
    const { w } = mountButton({ filters: TWO })
    await w.find('button').trigger('click')
    await flushPromises()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(popover()).toBeNull()

    await w.find('button').trigger('click')
    await flushPromises()
    expect(popover()).not.toBeNull()
    document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    await flushPromises()
    expect(popover()).toBeNull()
  })

  it('Open in Findings carries the filters, and the scanner of a pinned panel', async () => {
    const { w, router } = mountButton({ filters: TWO, pinned: 'grype' })
    await w.find('button').trigger('click')
    await flushPromises()
    const open = [...popover()!.querySelectorAll('button')].find((b) => b.textContent === 'Open in Findings')!
    open.click()
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/findings')
    expect(router.currentRoute.value.query).toEqual({ namespace: '!kube-system', attr: 'kev', scanner: 'grype' })
    expect(popover()).toBeNull()
  })

  it('Open in Findings of a panel that follows the dashboard sends no scanner', async () => {
    const { w, router } = mountButton({ filters: TWO, pinned: null })
    await w.find('button').trigger('click')
    await flushPromises()
    ;[...popover()!.querySelectorAll('button')].find((b) => b.textContent === 'Open in Findings')!.click()
    await flushPromises()
    expect(router.currentRoute.value.query).not.toHaveProperty('scanner')
  })
})

describe('the filters button of Triage activity (issue 1063)', () => {
  const AUDIT = { action: ['risk_accept'], exclude_actor: ['bot'] }

  it('counts and names the audit filters', async () => {
    const { w } = mountButton({ panelName: 'Triage activity', auditFilters: AUDIT })
    expect(w.find('button').text()).toBe('2 filters')
    await w.find('button').trigger('click')
    await flushPromises()
    expect([...popover()!.querySelectorAll('.pf-item')].map((li) => li.textContent)).toEqual([
      'Action is Risk accepted',
      'User is not bot',
    ])
    expect(popover()!.querySelector('.pf-intro')?.textContent).toBe('The numbers of this panel count only these changes.')
  })

  it('opens the Audit log with the same filters and the entities that the panel counts', async () => {
    const { w, router } = mountButton({ panelName: 'Triage activity', auditFilters: AUDIT })
    await w.find('button').trigger('click')
    await flushPromises()
    const open = [...popover()!.querySelectorAll('button')].find((b) => b.textContent === 'Open in Audit log')!
    open.click()
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/audit')
    expect(router.currentRoute.value.query).toEqual({ entity: 'finding,decision', action: 'risk_accept', actor: '!bot' })
  })

  it('shows no button when the panel has no audit filters', () => {
    for (const auditFilters of [null, undefined, {}]) {
      const { w } = mountButton({ panelName: 'Triage activity', auditFilters })
      expect(w.find('button').exists()).toBe(false)
      w.unmount()
    }
  })
})

describe('the filters text of Scan ingest, which counts images (issue 1293)', () => {
  it('says that the numbers count only these images', async () => {
    const { w } = mountButton({ panelName: 'Scan ingest', filters: { present: true, namespace: ['shop'] }, counts: 'images' })
    await w.find('button').trigger('click')
    await flushPromises()
    expect(popover()!.querySelector('.pf-intro')?.textContent).toBe('The numbers of this panel count only these images.')
  })

  it('says scans in the help of the Filters field of its settings, and findings on the other panels', () => {
    setActivePinia(createPinia())
    const help = (panel: 'scan-ingest' | 'findings-summary') => {
      const anchor = document.createElement('div')
      document.body.appendChild(anchor)
      const w = mount(PanelSettings, {
        props: { panel: { key: 'k', panel, x: 0, y: 0, w: 2, h: 'short' }, dashboardScanner: 'all', anchor, clusterId: null, t: null, windowDays: 30 },
        attachTo: document.body,
      })
      const text = [...document.body.querySelectorAll('.ps-help')].map((p) => p.textContent).at(-1)
      w.unmount()
      return text
    }
    expect(help('scan-ingest')).toBe('The panel counts only the images that match these filters.')
    expect(help('findings-summary')).toBe('The panel counts only the findings that match these filters.')
  })
})
