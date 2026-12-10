/**
 * Where each level of the layered shadows is used (DESIGN.md §12 tip 7, operator ruling 2026-12-09
 * on A/B pictures, issue 1347). tokens.spec.ts holds the values; this spec holds the surfaces:
 * cards rest, menus float, windows, the side panel and the toasts sit highest, the buttons stand on
 * their edge or bevel, and the pinned column of a scrolled table fades at its edge.
 */
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

import UiButton from '@/components/ui/UiButton.vue'

const SRC = join(__dirname, '..')
const read = (rel: string) => readFileSync(join(SRC, rel), 'utf8')
const base = read('styles/base.css')
const button = read('components/ui/UiButton.vue')

/** the body of the first rule whose selector list is exactly `selector` */
const rule = (css: string, selector: string): string => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(`(?:^|\\n)${esc} \\{([^}]*)\\}`).exec(css)?.[1] ?? ''
}

describe('the resting and floating levels', () => {
  it('a card and a table card rest on --shadow', () => {
    expect(rule(base, '.card')).toContain('box-shadow: var(--shadow);')
    expect(rule(base, '.tbl-card')).toContain('box-shadow: var(--shadow);')
  })

  it('a menu floats on --dd-shadow, and a popover keeps its --pop-drop edge', () => {
    expect(rule(base, '.dd-menu')).toContain('box-shadow: var(--dd-shadow);')
    expect(rule(base, '.dd-menu--band')).toContain('filter: var(--pop-drop);')
  })
})

describe('the overlay level', () => {
  it.each([
    ['components/ui/ModalShell.vue', '.modal'],
    ['components/ui/SlideoverShell.vue', '.so-panel'],
    ['components/ui/ToastStack.vue', '.toast'],
  ])('%s sits highest, on --shadow-overlay', (file, selector) => {
    expect(rule(read(file), selector)).toContain('box-shadow: var(--shadow-overlay);')
  })
})

describe('the button level', () => {
  it('the bordered and control buttons stand on the control edge', () => {
    expect(rule(button, '.ui-btn--bordered,\n.ui-btn--control')).toContain('box-shadow: var(--control-edge);')
  })

  it('the primary has its bevel, after the head rule, so a primary in a screen head keeps it', () => {
    const head = button.indexOf('\n.ui-btn--head {')
    const bevel = button.indexOf('\n.ui-btn--primary {\n  box-shadow: var(--shadow-primary);')
    expect(head).toBeGreaterThan(-1)
    expect(bevel).toBeGreaterThan(head)
  })

  it('a ghost, mini or quiet button outside a head has no shadow class', () => {
    for (const variant of ['ghost', 'mini', 'quiet'] as const) {
      const cls = mount(UiButton, { props: { variant }, slots: { default: 'Go' } }).classes()
      expect(cls).not.toContain('ui-btn--bordered')
      expect(cls).not.toContain('ui-btn--head')
    }
  })
})

describe('the scroll level', () => {
  it('the pinned column fades 10px past its edge in --scroll-edge, once the table scrolls', () => {
    const block = /@supports \(animation-timeline: scroll\(\)\) \{[\s\S]*?\n\}/.exec(base)?.[0] ?? ''
    expect(block).toContain('.tbl-scroll-pin .tbl td:first-child::after {')
    expect(block).toContain('inset: 0 -10px 0 auto;')
    expect(block).toContain('width: 10px;')
    expect(block).toContain('color-mix(in srgb, var(--scroll-edge) var(--tbl-pin-edge), transparent)')
    // a box-shadow on a pinned cell makes Chrome drop the subpixel text of the column
    expect(block).not.toMatch(/box-shadow/)
  })
})
