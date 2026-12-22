/**
 * Each button, link and clickable surface sinks 1px through the shared press skin (issue 1409).
 * This reads each template, so a new button with no press fails here, also when it has no pressed
 * state at all. The table rows are in row-press.spec.ts.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

import { parse as parseSfc } from 'vue/compiler-sfc'
import { describe, expect, it } from 'vitest'

import { withoutCssComments } from './helpers/css'
import { templateElements, vueFiles, type TemplateElement } from './helpers/templates'

const SRC = resolve(process.cwd(), 'src')

/** The surfaces that do not sink, by component and class, each with its reason. */
const NO_PRESS: Record<string, string> = {
  'components/ui/UiSegControl.vue .ui-seg-opt': 'an option of a switch: the operator kept the switch as it is',
  'components/ui/UiToggleGroup.vue .ui-tg-opt': 'an option of a switch: the operator kept the switch as it is',
  'components/dashboards/DashboardEditGrid.vue .dash-move': 'a handle that starts a drag',
  'components/findings/ColumnsMenu.vue .facet-row': 'a row that starts a drag; it sinks only when it cannot be dragged',
  'components/saved/SavedCard.vue .vc-link': 'the card lifts on hover, and a press puts it down 1px',
  'components/ui/RowLink.vue .row-link': 'the row or the card around the link sinks',
  'components/about/GuideLink.vue .gl-text': 'a link inside a sentence',
  'components/about/guide/DashboardsSection.vue .docs-link': 'a link inside a sentence',
  'components/about/guide/McpSection.vue .docs-link': 'a link inside a sentence',
  'components/ui/ModalShell.vue .modal-backdrop': 'the area around a window, not a control',
  'components/ui/SlideoverShell.vue .so-backdrop': 'the area around a side panel, not a control',
  'components/chrome/CommandPalette.vue .cp-backdrop': 'the area around the palette, not a control',
}

const LINK_OR_BUTTON = new Set(['button', 'a', 'RouterLink', 'router-link', 'RowLink'])
const PRESS = new Set(['press', 'press-card', 'press-card-link'])

const all = vueFiles().flatMap((file) => templateElements(file))
const isPressed = (e: TemplateElement) => e.classes.some((c) => PRESS.has(c))
/** the link of a table row: the row around it sinks (row-press.spec.ts) */
const isRowLink = (e: TemplateElement) => e.tag === 'RowLink' && e.parents.some((t) => t === 'tr' || t === 'Column')
const surfaces = all.filter(
  (e) => LINK_OR_BUTTON.has(e.tag) || (/^[a-z]+$/.test(e.tag) && e.tag !== 'tr' && e.tag !== 'component' && e.events.includes('click')),
)
const exceptionOf = (e: TemplateElement) => e.classes.map((c) => `${e.file} .${c}`).find((k) => k in NO_PRESS)

describe('each surface that a user presses sinks (issue 1409)', () => {
  it('each button, link and clickable element wears the press skin, or the list names it', () => {
    expect(surfaces.length).toBeGreaterThan(70) // guards against a hollow pass
    const missing = surfaces
      .filter((e) => !isPressed(e) && !isRowLink(e) && !exceptionOf(e))
      .map((e) => `${e.file}:${e.line} <${e.tag}> .${e.classes.join('.')}`)
    expect(missing).toEqual([])
  })

  it('a card that sinks has the link that sinks it, and such a link has its card', () => {
    const having = (c: string) => [...new Set(all.filter((e) => e.classes.includes(c)).map((e) => e.file))].sort()
    const count = (file: string, c: string) => all.filter((e) => e.file === file && e.classes.includes(c)).length
    expect(having('press-card').length).toBeGreaterThan(0)
    expect(having('press-card')).toEqual(having('press-card-link'))
    for (const file of having('press-card')) expect({ file, n: count(file, 'press-card') }).toEqual({ file, n: count(file, 'press-card-link') })
  })

  it('the list holds no stale line', () => {
    const used = new Set(surfaces.filter((e) => !isPressed(e)).map(exceptionOf))
    expect(Object.keys(NO_PRESS).filter((k) => !used.has(k))).toEqual([])
  })

  it('an element that is a button only for some rows sinks only then', () => {
    const feed = all.find((e) => e.file.endsWith('ActivityFeed.vue') && e.tag === 'component')!
    expect(feed.classExpr).toContain("'feed-linked press': row.finding")
    const columns = all.find((e) => e.file.endsWith('ColumnsMenu.vue') && e.tag === 'button')!
    expect(columns.classExpr).toMatch(/'?press'?: !props\.reorderable/)
  })

  it('a pressed surface with a transition list of its own names translate in it', () => {
    const rules = (css: string) =>
      [...withoutCssComments(css).matchAll(/([^{}]+)\{([^{}]*)\}/g)].flatMap((m) => {
        const list = /(?:^|[;\s])transition:([^;]+)/.exec(m[2]!)?.[1]?.trim()
        return !list || list === 'none' ? [] : m[1]!.split(',').map((sel) => ({ sel: sel.trim(), list }))
      })
    const base = rules(readFileSync(join(SRC, 'styles/base.css'), 'utf8'))
    const own = new Map<string, ReturnType<typeof rules>>()
    const stylesOf = (file: string) => {
      if (!own.has(file)) {
        const sfc = parseSfc(readFileSync(join(SRC, file), 'utf8')).descriptor
        own.set(file, rules(sfc.styles.map((s) => s.content).join('\n')))
      }
      return own.get(file)!
    }
    const sinks = all.filter((e) => e.classes.includes('press') || e.classes.includes('press-card') || e.classExpr.includes('press'))
    let checked = 0
    const missing = sinks.flatMap((e) => {
      const names = new Set([...e.classes, ...(e.classExpr.match(/[\w-]+/g) ?? [])])
      return [...base, ...stylesOf(e.file)]
        // a selector of the element itself: a tag and classes that it wears, with no state and no parent
        .filter(({ sel }) => {
          const m = /^([a-z]*)((?:\.[\w-]+)*)$/.exec(sel)
          if (!m || (!m[1] && !m[2]) || (m[1] && m[1] !== e.tag)) return false
          return m[2]!.split('.').filter(Boolean).every((c) => names.has(c))
        })
        .filter(({ list }) => {
          checked += 1
          return !/\btranslate var\(--dur-quick\) var\(--ease-out\)/.test(list)
        })
        .map(({ sel }) => `${e.file}:${e.line} ${sel}`)
    })
    expect(checked).toBeGreaterThan(20) // guards against a hollow pass
    expect([...new Set(missing)]).toEqual([])
  })

  it('an item of the sidebar gets the press fill of the sidebar', () => {
    const css = withoutCssComments(readFileSync(join(SRC, 'components/chrome/SideNav.vue'), 'utf8'))
    expect(css).toMatch(/\.side-item:active \{\s*background: var\(--side-active-bg\);\s*\}/)
  })
})
