/**
 * The cluster glyph ("Clean 15px", operator ruling 2026-12-10, issue 1347): 28px, `--r-sm`, a bold
 * letter in `--text-glyph`, on its own layer, so the letter is smoothed in gray and does not look
 * pixelated at 1x to 1.5x. The cluster switcher and the table of All clusters use this one piece.
 * The switcher shows the state dot of the selected cluster before its name.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { parse as parseSfc } from 'vue/compiler-sfc'

import { scannerFreshnessApiV1ScannersFreshnessGet } from '@/api/generated'
import ClusterGlyph from '@/components/chrome/ClusterGlyph.vue'
import ClusterSwitcher from '@/components/chrome/ClusterSwitcher.vue'
import ScannerFreshnessBanner from '@/components/system/ScannerFreshnessBanner.vue'
import { useClusterStore } from '@/stores/cluster'
import { useFreshnessStore } from '@/stores/freshness'

vi.mock('@/api/generated', async (importOriginal) =>
  (await import('./helpers/mockSdk')).mockSdk(importOriginal, {
    scannerFreshnessApiV1ScannersFreshnessGet: vi.fn<() => Promise<unknown>>(),
    getStalenessApiV1SettingsStalenessGet: vi.fn<() => Promise<unknown>>().mockResolvedValue({
      data: { staleness: { freshness_days: 3, scanner_down_days: 7 }, per_cluster_override: false },
      response: { ok: true, status: 200 },
    }),
  }),
)

const SRC = join(__dirname, '..')
const read = (rel: string) => readFileSync(join(SRC, rel), 'utf8')
const styles = (rel: string) => parseSfc(read(rel)).descriptor.styles.map((s) => s.content).join('\n')
const template = (rel: string) => parseSfc(read(rel)).descriptor.template!.content

describe('ClusterGlyph', () => {
  it('shows the first letter of the name in upper case, hidden from a screen reader', () => {
    const w = mount(ClusterGlyph, { props: { name: 'beta' } })
    expect(w.text()).toBe('B')
    expect(w.attributes('aria-hidden')).toBe('true')
  })

  it('shows a question mark for a name with no letter', () => {
    expect(mount(ClusterGlyph, { props: { name: '' } }).text()).toBe('?')
  })

  it('is 28px with the control radius, a bold letter of the glyph size, on its own layer', () => {
    const css = styles('components/chrome/ClusterGlyph.vue')
    for (const decl of [
      'width: 28px;',
      'height: 28px;',
      'border-radius: var(--r-sm);',
      'font-size: var(--text-glyph);',
      'font-weight: 700;',
      'will-change: transform;',
    ])
      expect(css).toContain(decl)
    expect(read('styles/tokens.css')).toContain('--text-glyph: 15px;')
  })

  it.each([
    ['components/chrome/ClusterSwitcher.vue'],
    ['components/chrome/ClusterMenu.vue'],
    ['components/dashboards/DashboardClusterSwitch.vue'],
    ['components/dashboards/FleetCards.vue'],
  ])(
    '%s uses the one glyph, with the cluster_id for its tone (issue 1409)',
    (file) => {
      expect(template(file)).toMatch(/<ClusterGlyph :name="[^"]+" :id="[^"]+\.cluster_id"( small)? \/>/)
    },
  )

  it('takes the tone of its cluster_id, and stays slate without one (issue 1409, option A3)', () => {
    const toned = mount(ClusterGlyph, { props: { name: 'alpha', id: '02600464-67b9-407d-b3ce-a2783a99af9e' } })
    expect(toned.classes()).toContain('cl-tone-1')
    const plain = mount(ClusterGlyph, { props: { name: 'alpha' } })
    expect(plain.classes().some((c) => c.startsWith('cl-tone-'))).toBe(false)
    expect(styles('components/chrome/ClusterGlyph.vue')).toContain('background: var(--cl, var(--slate));')
  })

  it('has a small size of 24px for a menu row', () => {
    const w = mount(ClusterGlyph, { props: { name: 'beta', id: 'c-b', small: true } })
    expect(w.classes()).toContain('cluster-glyph--sm')
    const small = styles('components/chrome/ClusterGlyph.vue').match(/\.cluster-glyph--sm \{([^}]*)\}/)![1]!
    expect(small).toMatch(/^\s*width: 24px;\s*height: 24px;/)
    // the menu row keeps a thin letter and a 7px corner (issue 1409)
    expect(small).toContain('border-radius: 7px;')
    expect(small).toContain('font-weight: 600;')
  })

  it('the menu of the clusters uses the small kit glyph and draws none of its own (issue 1409)', () => {
    const tpl = template('components/chrome/ClusterMenu.vue')
    expect(tpl).toContain('<ClusterGlyph :name="c.cluster_name" :id="c.cluster_id" small />')
    expect(tpl).not.toMatch(/class="glyph/)
    expect(styles('components/chrome/ClusterMenu.vue')).not.toMatch(/\.glyph\b/)
  })

  it('on the slate bar the glyph keeps its tone and gets the light rim (issue 1409)', () => {
    const css = styles('components/chrome/ClusterSwitcher.vue')
    expect(css).toMatch(/\.cluster-btn \.cluster-glyph \{\s*box-shadow: var\(--bar-glyph-rim\);\s*\}/)
    expect(css).not.toMatch(/\.cluster-glyph \{[^}]*background/)
    expect(read('styles/tokens.css')).toContain('--bar-glyph-rim: inset 0 0 0 1px rgba(255, 255, 255, 0.24);')
  })

  it('the cards of All clusters draw no glyph of their own', () => {
    expect(template('components/dashboards/FleetCards.vue')).not.toMatch(/class="glyph/)
    expect(styles('components/dashboards/FleetCards.vue')).not.toMatch(/\.glyph\s*\{/)
  })
})

describe('the state dot of the cluster switcher', () => {
  beforeEach(() => setActivePinia(createPinia()))

  function mountSwitcher() {
    const clusters = useClusterStore()
    clusters.clusters = [{ cluster_id: 'c-alpha', cluster_name: 'alpha' }]
    clusters.selectedId = 'c-alpha'
    return mount(ClusterSwitcher)
  }
  const dotClass = (w: ReturnType<typeof mount>) =>
    w.find('.cluster-btn .name .cl-dot').classes().find((c) => c.startsWith('cl-dot--'))

  it('stands before the name, gray until the freshness read is back', () => {
    const w = mountSwitcher()
    expect(w.find('.cluster-btn .name').element.firstElementChild?.classList.contains('cl-dot')).toBe(true)
    expect(w.find('.cl-dot').attributes('aria-hidden')).toBe('true')
    expect(dotClass(w)).toBe('cl-dot--none')
  })

  it('follows the freshness result that the banner stores', async () => {
    const w = mountSwitcher()
    const freshness = useFreshnessStore()
    freshness.check = { kind: 'ok', checkedAt: 0, rows: [{ scanner: 'trivy', last_ingest_at: '2026-12-01T00:00:00Z', silent_for_seconds: 60 }] }
    await w.vm.$nextTick()
    expect(dotClass(w)).toBe('cl-dot--ok')
    freshness.check = { kind: 'ok', checkedAt: 0, rows: [{ scanner: 'trivy', last_ingest_at: '2026-11-01T00:00:00Z', silent_for_seconds: 40 * 86_400 }] }
    await w.vm.$nextTick()
    expect(dotClass(w)).toBe('cl-dot--silent')
  })

  it('reads the result of the banner, so the freshness read goes out once', async () => {
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockReset().mockResolvedValue({
      data: { scanners: [{ scanner: 'trivy', last_ingest_at: '2026-11-01T00:00:00Z', silent_for_seconds: 40 * 86_400 }] },
      response: { ok: true, status: 200 },
    } as never)
    const w = mountSwitcher()
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:any(.*)*', component: { template: '<div />' } }] })
    const banner = mount(ScannerFreshnessBanner, { global: { plugins: [router] } })
    await flushPromises()
    expect(dotClass(w)).toBe('cl-dot--silent')
    expect(scannerFreshnessApiV1ScannersFreshnessGet).toHaveBeenCalledTimes(1)
    banner.unmount()
  })

  it('turns amber when the warning window opens, with no refresh of the cluster list', async () => {
    vi.useFakeTimers()
    try {
      const start = Date.parse('2026-12-10T12:00:00Z')
      vi.setSystemTime(start)
      const clusters = useClusterStore()
      clusters.clusters = [
        {
          cluster_id: 'c-alpha',
          cluster_name: 'alpha',
          // the warning window opens 5 minutes from now
          warns_at: new Date(start + 5 * 60_000).toISOString(),
          retires_at: new Date(start + 7 * 86_400_000).toISOString(),
        },
      ]
      clusters.selectedId = 'c-alpha'
      const w = mount(ClusterSwitcher)
      useFreshnessStore().check = { kind: 'ok', checkedAt: 0, rows: [] }
      await w.vm.$nextTick()
      expect(dotClass(w)).toBe('cl-dot--ok')
      await vi.advanceTimersByTimeAsync(10 * 60_000)
      expect(dotClass(w)).toBe('cl-dot--retiring')
    } finally {
      vi.useRealTimers()
    }
  })

  it('has a color for each state', () => {
    const css = styles('components/chrome/ClusterSwitcher.vue')
    expect(css).toMatch(/\.cl-dot \{[^}]*background: var\(--health-none-dot\);/)
    expect(css).toMatch(/\.cl-dot--ok \{\s*background: var\(--health-ok-dot\);/)
    expect(css).toMatch(/\.cl-dot--silent \{\s*background: var\(--bar-dot-down\);/)
    expect(css).toMatch(/\.cl-dot--retiring \{\s*background: var\(--bar-dot-degraded\);/)
  })
})
