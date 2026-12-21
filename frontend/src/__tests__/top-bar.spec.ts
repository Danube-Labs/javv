/**
 * The slate top bar (issue 1347, operator rulings 2026-12-09 and 2026-12-10 on the live page): no
 * page name, the cluster switcher and the time picker at the left, the search in a middle column
 * of 320px at most, the bell and the avatar at the right. The bar is 57px with its line, as the
 * sidebar head. The three wide controls wear the `.bar-control` skin of base.css, and a past time
 * gives the time picker an amber rim.
 */
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { parse as parseSfc } from 'vue/compiler-sfc'

import GlobalTimePicker from '@/components/time-travel/GlobalTimePicker.vue'
import { useTimeTravelStore } from '@/stores/timeTravel'

const SRC = join(__dirname, '..')
const read = (rel: string) => readFileSync(join(SRC, rel), 'utf8')
const sfc = (rel: string) => parseSfc(read(rel)).descriptor
const styles = (rel: string) => sfc(rel).styles.map((s) => s.content).join('\n')
const base = read('styles/base.css')

/** the body of the first rule whose selector list is exactly `selector` */
const rule = (css: string, selector: string): string => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(`(?:^|\\n)${esc} \\{([^}]*)\\}`).exec(css)?.[1] ?? ''
}

const header = /<header class="topbar">([\s\S]*?)<\/header>/.exec(sfc('layouts/AppShell.vue').template!.content)?.[1] ?? ''

describe('the order of the bar', () => {
  it('starts with the cluster switcher and the time picker, the search in the middle, the bell and the avatar last', () => {
    const order = [...header.matchAll(/<(ClusterSwitcher|GlobalTimePicker|NotificationBell|UserMenu)\b|class="global-search\b/g)].map(
      (m) => m[1] ?? 'search',
    )
    expect(order).toEqual(['ClusterSwitcher', 'GlobalTimePicker', 'search', 'NotificationBell', 'UserMenu'])
    expect(header).toMatch(/<div class="topbar-left">\s*<ClusterSwitcher \/>\s*<GlobalTimePicker \/>\s*<\/div>/)
    expect(header).toMatch(/<div class="topbar-mid">\s*<button[^>]*class="global-search/)
  })

  it('names no page: the only text it prints is the key of the search', () => {
    expect([...header.matchAll(/\{\{([^}]*)\}\}/g)].map((m) => m[1]!.trim())).toEqual(['metaKeyLabel'])
    expect(header).not.toMatch(/route|RouterLink|page-path/)
  })
})

describe('the size and the place of the bar', () => {
  const topbar = rule(styles('layouts/AppShell.vue'), '.topbar')

  it('is the slate, 57px with its line, so its line meets the line of the sidebar head', () => {
    expect(topbar).toContain('height: 57px;')
    expect(topbar).toContain('background: var(--slate);')
    expect(topbar).toContain('border-bottom: 1px solid var(--side-foot-line);')
  })

  it('holds the search in a middle column of 320px at most', () => {
    expect(topbar).toContain('grid-template-columns: minmax(min-content, 1fr) minmax(180px, 320px) minmax(min-content, 1fr);')
  })
})

/** the properties that the skin holds: a control that sets one again drifts from the bar */
const SKIN = ['background', 'border', 'border-color', 'height', 'border-radius', 'box-shadow', 'color', 'cursor', 'transition']
const skinCopies = (body: string) =>
  SKIN.filter((p) => new RegExp(`(?:^|[;{\\s])${p}\\s*:`).test(body))
/** every rule of `css` whose selector list has `selector` alone or with a state (:hover, :active,
 * :focus-visible). A named variant, such as `.time-range-hist`, is another class and may differ */
const controlRules = (css: string, selector: string): string[] => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const own = new RegExp(`^${esc}(?::[a-z-]+(?:\\([^)]*\\))?)*$`)
  return [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter((m) => m[1]!.split(',').some((s) => own.test(s.trim())))
    .map((m) => m[2]!)
}

describe('the wide controls wear the bar skin', () => {
  it.each([
    ['layouts/AppShell.vue', '.global-search'],
    ['components/chrome/ClusterSwitcher.vue', '.cluster-btn'],
    ['components/time-travel/GlobalTimePicker.vue', '.time-range'],
  ])('%s %s takes .bar-control and .press and sets none of their values again', (file, selector) => {
    const cls = selector.slice(1)
    expect(sfc(file).template!.content).toMatch(new RegExp(`class="${cls} bar-control press"`))
    const bodies = controlRules(styles(file), selector)
    expect(bodies.length).toBeGreaterThan(0)
    expect(bodies.flatMap(skinCopies)).toEqual([])
  })

  it('the check finds a planted copy of the skin and lets a layout property pass', () => {
    expect(skinCopies('\n  padding: 0 12px;\n  background: var(--panel);\n  height: 40px;\n')).toEqual(['background', 'height'])
    expect(skinCopies('\n  display: flex;\n  gap: 8px;\n')).toEqual([])
    // a second rule and a state rule count too, a variant class does not
    const css = '.x {\n  gap: 8px;\n}\n.x {\n  height: 36px;\n}\n.x:hover {\n  background: red;\n}\n.x-hist {\n  color: amber;\n}'
    expect(controlRules(css, '.x').flatMap(skinCopies)).toEqual(['height', 'background'])
  })

  it('the drop under a bar control is a dark slate, not black (tip 7, comment 7586179216)', () => {
    const tokens = read('styles/tokens.css')
    expect(tokens).toMatch(/--bar-control-edge: [^;]*rgba\(5, 8, 11, 0\.55\);/)
    expect(/--bar-control-(press-)?edge: [^;]*rgba\(0, 0, 0/.test(tokens)).toBe(false)
  })

  it('the skin has the ruled hover, press, focus and reduced motion', () => {
    expect(rule(base, '.bar-control')).toContain('box-shadow: var(--bar-control-edge);')
    expect(rule(base, '.bar-control:hover')).toContain('background: var(--bar-control-hover-bg);')
    expect(rule(base, '.bar-control:hover')).toContain('border-color: var(--bar-control-hover-line);')
    // the drop goes away on a press; the sink of 1px is the .press skin (issue 1409)
    expect(rule(base, '.bar-control:active')).toContain('box-shadow: var(--bar-control-press-edge);')
    expect(rule(base, '.bar-control:active')).not.toContain('transform')
    expect(rule(base, '.bar-control')).toContain('translate var(--dur-quick) var(--ease-out)')
    expect(rule(base, '.bar-control:focus-visible')).toContain('outline: var(--focus-ring);')
    const reduced = /@media \(prefers-reduced-motion: reduce\) \{\s*\.bar-control \{[\s\S]*?\n\}/.exec(base)?.[0] ?? ''
    expect(reduced).toContain('transition: none;')
    expect(reduced).toMatch(/\.bar-control:active \{\s*background: var\(--slate2\);/)
  })
})

describe('the dim text of the bar keeps AA on each fill (operator ruling Q1 B, 2026-12-10)', () => {
  it('the cluster ID, the chevron and the key hint are --side-fg at rest and --side-fg-hover on hover', () => {
    const sw = styles('components/chrome/ClusterSwitcher.vue')
    expect(rule(sw, '.cluster-btn .id,\n.cluster-btn .chev')).toContain('color: var(--side-fg);')
    expect(rule(sw, '.cluster-btn:hover .id,\n.cluster-btn:hover .chev')).toContain('color: var(--side-fg-hover);')
    const shell = styles('layouts/AppShell.vue')
    expect(rule(shell, '.global-search kbd')).toContain('color: var(--side-fg);')
    expect(rule(shell, '.global-search:hover kbd')).toContain('color: var(--side-fg-hover);')
  })
})

describe('the time picker at a past time', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('takes the amber rim, and loses it back at now', async () => {
    const w = mount(GlobalTimePicker)
    const button = () => w.find('button.time-range')
    expect(button().classes()).toContain('bar-control')
    expect(button().classes()).not.toContain('time-range-hist')
    useTimeTravelStore().rewindTo('2026-11-01T12:00:00Z')
    await w.vm.$nextTick()
    expect(button().classes()).toContain('time-range-hist')
    useTimeTravelStore().backToNow()
    await w.vm.$nextTick()
    expect(button().classes()).not.toContain('time-range-hist')
  })

  it('the rim is amber and the text light amber; the hover keeps both readable', () => {
    const css = styles('components/time-travel/GlobalTimePicker.vue')
    expect(rule(css, '.time-range-hist')).toContain('border-color: var(--amber);')
    expect(rule(css, '.time-range-hist')).toContain('color: var(--hist-bg);')
    expect(rule(css, '.time-range-hist svg')).toContain('color: var(--amber);')
    expect(rule(css, '.time-range-hist:hover')).toContain('border-color: var(--hist-line);')
  })
})
