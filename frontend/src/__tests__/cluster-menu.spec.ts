/**
 * THE menu of the clusters (issue 1409, K2): the top-bar switcher and the cluster switch of a
 * dashboard open the one `ClusterMenu`, and a pick in either selects the one cluster of the top bar.
 */
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { parse as parseSfc } from 'vue/compiler-sfc'

import ClusterMenu from '@/components/chrome/ClusterMenu.vue'
import DashboardClusterSwitch from '@/components/dashboards/DashboardClusterSwitch.vue'
import { useClusterStore } from '@/stores/cluster'

const CLUSTERS = [
  { cluster_id: 'c-alpha-0001', cluster_name: 'alpha' },
  { cluster_id: 'c-beta-00002', cluster_name: 'beta' },
]
const template = (rel: string) =>
  parseSfc(readFileSync(join(__dirname, '..', rel), 'utf8')).descriptor.template!.content

beforeEach(() => setActivePinia(createPinia()))

describe('ClusterMenu', () => {
  it('lists each cluster with its kit glyph, name and id, and marks the selected one', () => {
    const w = mount(ClusterMenu, { props: { clusters: CLUSTERS, selectedId: 'c-beta-00002' } })
    const rows = w.findAll('.item')
    expect(rows.map((r) => r.find('.name').text())).toEqual(['alpha', 'beta'])
    expect(rows.map((r) => r.find('.id').text())).toEqual(['c-alpha-0001', 'c-beta-00002'])
    expect(rows.map((r) => r.classes().includes('on'))).toEqual([false, true])
    expect(rows[0]!.find('.cluster-glyph.cluster-glyph--sm').text()).toBe('A')
    expect(w.find('.head').text()).toBe('Clusters · by ID')
  })

  it('a pick emits the cluster_id, and the host selects it', async () => {
    const w = mount(ClusterMenu, { props: { clusters: CLUSTERS, selectedId: 'c-alpha-0001' } })
    await w.findAll('.item')[1]!.trigger('click')
    expect(w.emitted('select')).toEqual([['c-beta-00002']])
  })

  it.each([['components/chrome/ClusterSwitcher.vue'], ['components/dashboards/DashboardClusterSwitch.vue']])(
    '%s opens the one menu and draws no menu of its own',
    (file) => {
      const tpl = template(file)
      expect(tpl).toContain('<ClusterMenu')
      expect(tpl).not.toMatch(/class="(menu|item|glyph)/)
    },
  )
})

describe('the cluster switch of a dashboard (issue 1409, K2)', () => {
  function mountSwitch() {
    const clusters = useClusterStore()
    clusters.clusters = CLUSTERS
    clusters.selectedId = 'c-alpha-0001'
    return { w: mount(DashboardClusterSwitch, { attachTo: document.body }), clusters }
  }

  it('is a head button with the glyph, the name of the top-bar cluster and a chevron', () => {
    const { w } = mountSwitch()
    const btn = w.find('button.dash-cluster-btn')
    expect(btn.classes()).toEqual(expect.arrayContaining(['ui-btn', 'ui-btn--control', 'ui-btn--head']))
    expect(btn.find('.cluster-glyph--sm').text()).toBe('A')
    expect(btn.find('.dash-cluster-name').text()).toBe('alpha')
    // the name of the control has its visible text, for a screen reader and for voice control
    expect(btn.attributes('aria-label')).toBe('Cluster: alpha')
    expect(btn.attributes('aria-expanded')).toBe('false')
    // the 24px glyph fits the 30px of a head control: 2px above and below (issue 1039)
    const css = parseSfc(readFileSync(join(__dirname, '..', 'components/dashboards/DashboardClusterSwitch.vue'), 'utf8'))
      .descriptor.styles.map((st) => st.content)
      .join('\n')
    expect(css).toMatch(/\.dash-cluster-btn \{[^}]*padding-top: 2px;\s*padding-bottom: 2px;/)
    w.unmount()
  })

  it('a pick in its menu selects the cluster of the top bar and closes the menu', async () => {
    const { w, clusters } = mountSwitch()
    await w.find('button.dash-cluster-btn').trigger('click')
    expect(w.find('button.dash-cluster-btn').attributes('aria-expanded')).toBe('true')
    await w.findAll('.item')[1]!.trigger('click')
    expect(clusters.selectedId).toBe('c-beta-00002')
    expect(w.find('.dash-cluster-name').text()).toBe('beta')
    expect(w.find('.menu').exists()).toBe(false)
    w.unmount()
  })

  it('shows nothing while no cluster is selected', () => {
    useClusterStore().clusters = CLUSTERS
    expect(mount(DashboardClusterSwitch).find('button').exists()).toBe(false)
  })
})
