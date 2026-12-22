/**
 * The cluster cards of All clusters (issue 1347, concept B, operator rulings of 2026-12-10): one
 * box for each scanner with the counts of that scanner only, never a sum of the two; each count a
 * link to the findings behind it; three link layers (DESIGN.md §5, clickable cards).
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { flushPromises, mount } from '@vue/test-utils'
import { parse as parseSfc } from '@vue/compiler-sfc'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import SevLetter from '@/components/chips/SevLetter.vue'
import FleetCards from '@/components/dashboards/FleetCards.vue'
import { clusterToneClass } from '@/lib/clusterColor'
import type { ScannerLens } from '@/lib/scannerLens'
import { useAllClustersStore, type ClusterRow } from '@/stores/allClusters'
import { useClusterStore } from '@/stores/cluster'

const b = (key: string, trivy: number, grype: number) => ({ key, count: trivy + grype, by_scanner: { trivy, grype } })

function row(over: Partial<ClusterRow> = {}): ClusterRow {
  return {
    cluster_id: 'c-1',
    cluster_name: 'prod',
    facets: {
      present: [b('true', 60, 40)],
      severity: [b('critical', 3, 5), b('high', 10, 12), b('medium', 20, 15), b('low', 7, 4), b('negligible', 1, 0), b('unknown', 19, 4)],
      kev: [b('true', 0, 2)],
      fixable: [b('true', 30, 10)],
      disagree: [b('true', 9, 9)],
      state: [b('open', 50, 30), b('acknowledged', 5, 5), b('resolved', 5, 5)],
    },
    freshness: [{ scanner: 'trivy', last_ingest_at: '2026-12-10T08:00:00Z', silent_for_seconds: 7200 }],
    imagesCount: 27,
    replicas: 33,
    failed: false,
    schedule: { last_scan_at: null, warns_at: null, retires_at: null },
    ...over,
  } as ClusterRow
}

const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: '/', component: { template: '<div />' } },
    { path: '/overview', component: { template: '<div />' } },
    { path: '/findings', component: { template: '<div />' } },
  ],
})

function mountCards(rows: ClusterRow[], scanner: ScannerLens = 'all') {
  useAllClustersStore().rows = rows
  return mount(FleetCards, { props: { scanner, thresholdS: 3 * 86_400 }, global: { plugins: [router] } })
}
/** the query of a link, as a plain object */
const query = (href: string | undefined) => Object.fromEntries(new URL(href ?? '', 'http://x').searchParams)
const path = (href: string | undefined) => new URL(href ?? '', 'http://x').pathname

beforeEach(() => setActivePinia(createPinia()))

describe('the cluster cards', () => {
  it('one box for each scanner, with the counts of that scanner only', () => {
    const w = mountCards([row()])
    const [trivy, grype] = w.findAll('.fc-sc')
    // a labelled group, not a landmark: a page of many clusters would have two regions for each
    expect(trivy!.element.tagName).toBe('DIV')
    expect(trivy!.attributes('role')).toBe('group')
    expect(trivy!.attributes('aria-label')).toBe('trivy on prod')
    expect(trivy!.get('.fc-sc-total').text()).toBe('60 findings')
    expect(grype!.get('.fc-sc-total').text()).toBe('40 findings')
    // Critical, High and KEV in large type
    expect(trivy!.findAll('.fc-num').map((n) => n.text())).toEqual(['3', '10', '0'])
    expect(grype!.findAll('.fc-num').map((n) => n.text())).toEqual(['5', '12', '2'])
    // Medium, Low, Negligible and Unknown as tags with the first letter
    expect(trivy!.findAll('.fc-tags li').map((t) => t.text())).toEqual(['M20', 'L7', 'N1', 'U19'])
    expect(grype!.text()).toContain('Fix available: 10 (25%)')
    // no number of a box is the sum of the two scanners
    expect(w.findAll('.fc-sc').map((s) => s.text()).join(' ')).not.toMatch(/\b100 findings\b/)
  })

  it('red marks only a critical or KEV count above 0', () => {
    const w = mountCards([row()])
    const alarms = (i: number) => w.findAll('.fc-sc')[i]!.findAll('.fc-num').map((n) => n.classes('fc-alarm'))
    expect(alarms(0)).toEqual([true, false, false]) // trivy: no KEV finding
    expect(alarms(1)).toEqual([true, false, true])
  })

  it('the name opens the Overview, and each count opens the findings behind it, in that cluster', () => {
    const w = mountCards([row()])
    const title = w.get('a.fc-title')
    expect(path(title.attributes('href'))).toBe('/overview')
    expect(query(title.attributes('href'))).toEqual({ cluster: 'c-1' })
    const box = w.findAll('.fc-sc')[1]!
    const links = box.findAll('a').map((a) => query(a.attributes('href')))
    expect(links).toEqual([
      { cluster: 'c-1', scanner: 'grype' },
      { cluster: 'c-1', scanner: 'grype', severity: 'critical' },
      { cluster: 'c-1', scanner: 'grype', severity: 'high' },
      { cluster: 'c-1', scanner: 'grype', attr: 'kev' },
      { cluster: 'c-1', scanner: 'grype', severity: 'medium' },
      { cluster: 'c-1', scanner: 'grype', severity: 'low' },
      { cluster: 'c-1', scanner: 'grype', severity: 'negligible' },
      { cluster: 'c-1', scanner: 'grype', severity: 'unknown' },
      { cluster: 'c-1', scanner: 'grype', attr: 'fixable' },
    ])
    const foot = w.get('.fc-foot').findAll('a').map((a) => query(a.attributes('href')))
    expect(foot).toEqual([
      { cluster: 'c-1', state: 'open' },
      { cluster: 'c-1', attr: 'disagree' },
    ])
  })

  it('with one scanner on the switch, the foot links open the findings of that scanner', () => {
    const w = mountCards([row()], 'grype')
    expect(w.findAll('.fc-sc')).toHaveLength(1)
    const foot = w.get('.fc-foot').findAll('a').map((a) => query(a.attributes('href')))
    expect(foot).toEqual([
      { cluster: 'c-1', state: 'open', scanner: 'grype' },
      { cluster: 'c-1', attr: 'disagree', scanner: 'grype' },
    ])
  })

  it('a click on a count selects the cluster first, then opens the findings', async () => {
    await router.push('/')
    const w = mountCards([row(), row({ cluster_id: 'c-2', cluster_name: 'beta' })])
    const beta = w.findAll('.fc-card')[1]!
    await beta.findAll('.fc-sc')[0]!.findAll('.fc-kpis a')[0]!.trigger('click')
    await flushPromises()
    expect(useClusterStore().selectedId).toBe('c-2')
    expect(router.currentRoute.value.path).toBe('/findings')
    expect(router.currentRoute.value.query).toEqual({ scanner: 'trivy', severity: 'critical' })
  })

  it('the foot gives the triaged share and the disagreements: vulnerabilities of one scanner, findings of the switch', () => {
    const w = mountCards([row()])
    const foot = w.get('.fc-foot').text().replace(/\s+/g, ' ')
    expect(foot).toContain('Triaged: 20%') // (10 acknowledged + 10 resolved) of 100
    expect(foot).toContain('The scanners disagree on the severity of 9 vulnerabilities (18 findings).')
  })

  it('the head gives the inventory and the last scan', () => {
    const w = mountCards([row()])
    expect(w.get('.fc-id').text()).toContain('27 images · 33 replicas')
    expect(w.get('.fc-state').text()).toContain('Last scan: 2 hours ago')
    // the card link covers the head, so a title on its parts would never show
    expect(w.find('.fc-head [title]:not(.fc-title)').exists()).toBe(false)
  })

  it('a cluster whose read failed shows no counts, not zeros', () => {
    const w = mountCards([row({ failed: true, facets: {} })])
    expect(w.find('.fc-sc').exists()).toBe(false)
    expect(w.find('.fc-foot').exists()).toBe(false)
    expect(w.get('.fc-failed').text()).toBe('JAVV cannot read the counts of this cluster.')
    expect(w.get('.fc-title').text()).toContain('prod')
  })

  it('has no note under the cards', () => {
    const w = mountCards([row()])
    expect(w.text()).not.toContain('send their scans over HTTPS')
  })
})

describe('the tone of a cluster card (issue 1409, option A3)', () => {
  it('a card and its glyph carry the tone of the cluster_id', () => {
    const w = mountCards([row()])
    const tone = clusterToneClass('c-1')
    expect(w.find('.fc-card').classes()).toContain(tone)
    expect(w.find('.fc-card .cluster-glyph').classes()).toContain(tone)
  })
})

describe('the link layers of a card (DESIGN.md §5, clickable cards)', () => {
  const css = parseSfc(readFileSync(join(__dirname, '..', 'components/dashboards/FleetCards.vue'), 'utf8'))
    .descriptor.styles.map((s) => s.content)
    .join('\n')
  const rule = (sel: string) => {
    const at = css.indexOf(`${sel} {`)
    return at < 0 ? '' : css.slice(at, css.indexOf('}', at))
  }

  it('the name covers the card, so a click on a free part of the card opens the Overview', () => {
    expect(rule('.fc-card')).toContain('position: relative;')
    expect(rule('.fc-title::after')).toMatch(/position: absolute;\s+inset: 0;/)
  })
  it('a scanner box sits above that layer, and its total covers the box', () => {
    expect(rule('.fc-sc')).toMatch(/position: relative;\s+z-index: 1;/)
    expect(rule('.fc-sc-main::after')).toMatch(/position: absolute;\s+inset: 0;/)
  })
  it('the count links sit above the box link, and the foot links above the card link', () => {
    expect(rule('.fc-sc :deep(.row-link:not(.fc-sc-main))')).toMatch(/position: relative;\s+z-index: 1;/)
    expect(rule('.fc-foot :deep(.row-link)')).toMatch(/position: relative;\s+z-index: 1;/)
  })
  it('the card keeps its white fill on hover and shows the hover by its edge', () => {
    expect(rule('.fc-card:hover')).toContain('border-color: var(--control-hover-line);')
    expect(rule('.fc-card:hover')).not.toContain('background')
  })
  it('a press sinks the card 1px, and a count or a foot link 1px, with the white fill kept (issue 1409)', () => {
    const source = readFileSync(join(__dirname, '..', 'components/dashboards/FleetCards.vue'), 'utf8')
    const tpl = parseSfc(source).descriptor.template!.content
    // the card and its name take the card skin of base.css: the card sinks when its name is pressed
    expect(tpl).toContain('class="card fc-card press-card"')
    expect(tpl).toContain('<RowLink class="fc-title press-card-link" ')
    // a scanner box and its total do the same: a press of the total sinks the box
    expect(tpl).toContain('class="fc-sc press-card"')
    expect(tpl).toMatch(/<RowLink\s+class="fc-sc-main press-card-link"/)
    expect(rule('.fc-sc')).toContain('translate var(--dur-quick) var(--ease-out)')
    // each count and foot link takes .press; the name and the box link do not
    const links = [...tpl.matchAll(/<RowLink\b[^>]*>/g)].map((m) => m[0])
    const counts = links.filter((l) => !/fc-title|fc-sc-main/.test(l))
    expect(counts).toHaveLength(7)
    for (const l of counts) expect(l).toContain('class="press"')
    // the skin moves translate: the card lists it, and an inline link becomes an inline block
    expect(rule('.fc-card')).toContain('translate var(--dur-quick) var(--ease-out)')
    expect(rule('.fc-card :deep(:where(.row-link.press))')).toContain('display: inline-block;')
    expect(css).not.toMatch(/:active[^{]*\{[^}]*(transform|top):/)
  })
  it('the head is a band of 10% of the tone of the cluster, with a line of 25% (issue 1409, option A3)', () => {
    const head = rule('.fc-head')
    expect(head).toContain('background: var(--cl-band);')
    expect(head).toContain('border-bottom: 1px solid var(--cl-band-line);')
    expect(head).toContain('margin: -22px -24px 16px;')
    expect(head).toContain('border-radius: calc(var(--r) - 1px) calc(var(--r) - 1px) 0 0;')
  })
  it('the focus ring goes around the card only, not around the name too', () => {
    expect(rule('.fc-card:has(.fc-title:focus-visible)')).toContain('outline: var(--focus-ring);')
    expect(rule('.fc-title:focus-visible')).toContain('outline: none;')
  })
  it('the three large numbers wrap in a narrow box, so a long number never leaves the box', () => {
    expect(rule('.fc-kpis')).toMatch(/display: flex;\s+flex-wrap: wrap;/)
  })
  it('a box takes the tint of its scanner on hover', () => {
    expect(rule('.fc-sc-trivy:hover')).toContain('background: var(--scanner-trivy-bg);')
    expect(rule('.fc-sc-grype:hover')).toContain('background: var(--scanner-grype-bg);')
  })
})

describe('SevLetter, the severity tag of a scanner box', () => {
  it('shows the first letter, has the word as its title, and takes the tokens of its level', () => {
    const w = mount(SevLetter, { props: { level: 'negligible' } })
    expect(w.text()).toBe('N')
    expect(w.attributes('title')).toBe('Negligible')
    expect(w.attributes('data-sev')).toBe('negligible')
  })
  it('a level that is not one of the six reads as unknown', () => {
    const w = mount(SevLetter, { props: { level: 'bogus' as never } })
    expect(w.attributes('data-sev')).toBe('unknown')
    expect(w.text()).toBe('U')
  })
})

/**
 * A change of the scanner switch (operator rulings 2026-12-11, issue 1365). The boxes of a card fade
 * out, take the new choice, and fade in. useFadeThrough runs the motion, and use-fade-through.spec.ts
 * tests it. The boxes are not made again, so the box that stays keeps its numbers (Q1 B).
 */
describe('a change of the scanner switch', () => {
  let ends: (() => void)[] = []
  beforeEach(() => {
    ends = []
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: (q: string) => ({ matches: false, media: q }),
    })
    HTMLElement.prototype.animate = function () {
      let end!: () => void
      const finished = new Promise<void>((res) => (end = res))
      ends.push(end)
      return { finished, cancel: () => {} } as unknown as Animation
    }
    HTMLElement.prototype.getAnimations = () => []
  })
  afterEach(() => {
    Reflect.deleteProperty(window, 'matchMedia')
    Reflect.deleteProperty(HTMLElement.prototype, 'animate')
    Reflect.deleteProperty(HTMLElement.prototype, 'getAnimations')
  })

  it('the boxes keep the old choice while they fade out, then show the new one', async () => {
    const w = mountCards([row()], 'all')
    await w.setProps({ scanner: 'trivy' })
    expect(w.findAll('.fc-sc')).toHaveLength(2)
    expect(ends).toHaveLength(1) // one group of boxes for each card
    ends.forEach((e) => e())
    await flushPromises()
    expect(w.findAll('.fc-sc').map((s) => s.attributes('aria-label'))).toEqual(['trivy on prod'])
  })

  it('the box that stays is the same box, so it keeps its numbers (Q1 B)', async () => {
    const w = mountCards([row()], 'all')
    const trivy = w.get('.fc-sc-trivy').element
    const critical = w.get('.fc-sc-trivy .fc-num .count-to').element
    await w.setProps({ scanner: 'trivy' })
    ends.forEach((e) => e())
    await flushPromises()
    // the same box and the same count: a count made again starts from 0
    expect(w.get('.fc-sc-trivy').element).toBe(trivy)
    expect(w.get('.fc-sc-trivy .fc-num .count-to').element).toBe(critical)
  })

  it('the foot of the card takes the new choice with the boxes, after the fade out', async () => {
    const w = mountCards([row()], 'all')
    const footQueries = () => w.findAll('.fc-foot a').map((a) => query(a.attributes('href')))
    expect(footQueries()).toEqual([{ cluster: 'c-1', state: 'open' }, { cluster: 'c-1', attr: 'disagree' }])
    await w.setProps({ scanner: 'trivy' })
    // during the fade out, the foot still belongs to the boxes that it sits under
    expect(footQueries()).toEqual([{ cluster: 'c-1', state: 'open' }, { cluster: 'c-1', attr: 'disagree' }])
    ends.forEach((e) => e())
    await flushPromises()
    expect(footQueries()).toEqual([
      { cluster: 'c-1', state: 'open', scanner: 'trivy' },
      { cluster: 'c-1', attr: 'disagree', scanner: 'trivy' },
    ])
  })

  it('the numbers of the foot change with the boxes too, after the fade out', async () => {
    // the value that a count ends on: the final text while it moves, else its text
    const triaged = (w: ReturnType<typeof mountCards>) => {
      const count = w.get('.fc-foot .count-to')
      return count.find('.count-to-final').exists() ? count.get('.count-to-final').text() : count.text()
    }
    const w = mountCards([row()], 'all')
    expect(triaged(w)).toBe('20%') // 20 of the 100 findings of the two scanners are handled
    await w.setProps({ scanner: 'trivy' })
    expect(triaged(w)).toBe('20%')
    ends.forEach((e) => e())
    await flushPromises()
    expect(triaged(w)).toBe('17%') // 10 of the 60 findings of trivy
  })

  it('reduced motion shows the new boxes at once', async () => {
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: (q: string) => ({ matches: q.includes('reduce'), media: q }),
    })
    const w = mountCards([row()], 'all')
    await w.setProps({ scanner: 'grype' })
    expect(w.findAll('.fc-sc').map((s) => s.attributes('aria-label'))).toEqual(['grype on prod'])
    expect(ends).toHaveLength(0)
  })
})
