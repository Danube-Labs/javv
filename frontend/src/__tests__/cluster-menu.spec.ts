/**
 * THE menu of the clusters: the switcher of the top bar opens `ClusterMenu`. The head of a dashboard
 * has no cluster button (operator ruling 2026-12-22).
 */
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { parse as parseSfc } from 'vue/compiler-sfc'

import ClusterMenu from '@/components/chrome/ClusterMenu.vue'

const CLUSTERS = [
  { cluster_id: 'c-alpha-0001', cluster_name: 'alpha' },
  { cluster_id: 'c-beta-00002', cluster_name: 'beta' },
]
const template = (rel: string) =>
  parseSfc(readFileSync(join(__dirname, '..', rel), 'utf8')).descriptor.template!.content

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

  it('the switcher of the top bar opens the one menu and draws no menu of its own', () => {
    const tpl = template('components/chrome/ClusterSwitcher.vue')
    expect(tpl).toContain('<ClusterMenu')
    expect(tpl).not.toMatch(/class="(menu|item|glyph)/)
  })

  it('the page of a dashboard has no cluster menu and no cluster button', () => {
    expect(template('views/DashboardView.vue')).not.toMatch(/<Cluster(Menu|Switcher)|<DashboardClusterSwitch/)
  })
})
