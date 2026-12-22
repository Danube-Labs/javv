/**
 * The style rules test (ui-foundations §Enforcement): a component that ADDS a hand-rolled color —
 * a hex/rgb literal in a .vue file or in script outside the sanctioned token modules — fails CI.
 * The baseline below may only SHRINK, never grow: fixing a violation removes its entry; adding
 * one is a build break, not a new baseline entry.
 *
 * stylelint already rejects raw colors in CSS; this catches what it can't reach — inline `style=`
 * bindings, color literals in script (chart options, dynamic styles), template attributes.
 */
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import ts from 'typescript'
import { parse as parseSfc } from 'vue/compiler-sfc'

import { withoutCssComments } from './helpers/css'
import { splitTopLevel } from './helpers/topLevel'

const SRC = resolve(process.cwd(), 'src')

/** Files allowed to carry color literals — the token sources themselves. */
const SANCTIONED = new Set(['styles/tokens.css', 'styles/tokens.ts', 'theme/preset.ts'])

/** Known pre-existing violations. May only shrink. */
const BASELINE = new Set<string>([])

const COLOR_LITERAL = /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    if (statSync(p).isDirectory())
      return name === '__tests__' || p.endsWith('api/generated') ? [] : walk(p)
    return /\.(vue|ts|css)$/.test(name) ? [p] : []
  })
}

describe('style rules — no new hand-rolled colors', () => {
  const offenders = walk(SRC)
    .map((p) => relative(SRC, p).split('\\').join('/'))
    .filter((rel) => !SANCTIONED.has(rel))
    .filter((rel) => COLOR_LITERAL.test(readFileSync(join(SRC, rel), 'utf8')))

  it('no color literals outside the sanctioned token modules', () => {
    const added = offenders.filter((f) => !BASELINE.has(f))
    expect(
      added,
      `hand-rolled color literal(s) — use tokens.css / tokens.ts instead (ui-foundations): ${added.join(', ')}`,
    ).toEqual([])
  })

  it('baseline only shrinks (remove fixed entries)', () => {
    const stale = [...BASELINE].filter((f) => !offenders.includes(f))
    expect(stale, `fixed — delete from BASELINE: ${stale.join(', ')}`).toEqual([])
  })
})

/**
 * "System arrow everywhere" (DESIGN.md §2, operator ruling 2026-07-10; bitten twice by
 * 2026-07-11 — ECharts series, then the sidebar anchors): `cursor: pointer` is banned in app
 * code. base.css rules the arrow globally; ECharts series carry `cursor: 'default'`
 * (overview-charts.spec pins those). Nothing may opt back into the hand.
 */
describe('style rules — no pointer cursor', () => {
  it('no `cursor: pointer` anywhere in src', () => {
    const hits = walk(SRC)
      .map((p) => relative(SRC, p).split('\\').join('/'))
      .filter((rel) => /cursor:\s*['"]?pointer/.test(readFileSync(join(SRC, rel), 'utf8')))
    expect(
      hits,
      `pointer cursor(s) — the arrow is ruled app-wide (DESIGN.md §2): ${hits.join(', ')}`,
    ).toEqual([])
  })
})

/**
 * "Nothing else animates layout" (DESIGN.md §9, issue 484). Animating width/height/padding/
 * margin relayouts the page on every frame; §9 rules two deliberate exceptions — the sidebar
 * collapse rail and the header card stretch (issue 902) — and states plainly that nothing else
 * does it. That sentence was true only by luck: the triage meter had been transitioning `width`
 * since M9d and surfaced through the anti-pattern detector, not through CI. Enforced here so the
 * claim stays true on its own, for CSS transitions and for `element.animate()` from script. Test
 * files are left out: they name these patterns on purpose.
 */
describe('style rules — nothing else animates layout', () => {
  /** No /g: a stateful regex would skip files on alternate `.test()` calls. A grid track
   * transition moves the layout as a height does, so it counts too (issue 1365). */
  const LAYOUT_TRANSITION = /transition(?:-property)?:[^;}]*\b(?:width|height|padding|margin|grid-template)\b/
  /** The same from script: an `element.animate()` whose keyframes move a layout property. */
  const LAYOUT_SCRIPT_ANIMATION =
    /\.animate\(\s*\[[^\]]*\b(?:width|height|padding|margin|gridTemplate(?:Rows|Columns)?)\s*:/
  /** A box property of the first four. The ruled row of Needs attention can move a grid track only. */
  const BOX_TRANSITION = /transition(?:-property)?:[^;}]*\b(?:width|height|padding|margin)\b/
  /** The §9-ruled layout animations. The first is the 226↔64px sidebar collapse rail. The second
   * is the header card that stretches to the right when its text gets longer (issue 902, operator
   * decision D3 A). The third is the row of Needs attention that opens and closes (issue 1365). */
  const RULED = ['components/chrome/SideNav.vue', 'composables/useStretchWidth.ts', 'components/dashboards/FleetAttention.vue']

  const offenders = walk(SRC)
    .map((p) => relative(SRC, p).split('\\').join('/'))
    .filter((rel) => !rel.startsWith('__tests__/'))
    .filter((rel) => {
      const source = readFileSync(join(SRC, rel), 'utf8')
      return LAYOUT_TRANSITION.test(source) || LAYOUT_SCRIPT_ANIMATION.test(source)
    })

  it('no layout animation outside the ruled exceptions of DESIGN.md §9', () => {
    const added = offenders.filter((f) => !RULED.includes(f))
    expect(
      added,
      `animates layout — transition transform/opacity instead (DESIGN.md §9): ${added.join(', ')}`,
    ).toEqual([])
  })

  it('each ruled exception is real, not a stale entry', () => {
    for (const ruled of RULED) {
      expect(offenders, `${ruled} no longer animates layout — drop it from RULED`).toContain(ruled)
    }
  })

  it('the check finds a grid track transition and lets an opacity transition pass', () => {
    expect(LAYOUT_TRANSITION.test('transition:\n    grid-template-rows var(--dur-panel) var(--ease-out);')).toBe(true)
    expect(LAYOUT_TRANSITION.test('transition: grid-template-columns 200ms;')).toBe(true)
    expect(LAYOUT_TRANSITION.test('transition: grid-template 200ms;')).toBe(true)
    expect(LAYOUT_TRANSITION.test('transition: opacity var(--dur-panel) var(--ease-out);')).toBe(false)
    expect(LAYOUT_SCRIPT_ANIMATION.test('el.animate([{ gridTemplateRows: "0fr" }, { gridTemplateRows: "1fr" }])')).toBe(true)
  })

  it('the row of Needs attention moves its grid track only, not a box property', () => {
    const source = readFileSync(join(SRC, 'components/dashboards/FleetAttention.vue'), 'utf8')
    expect(BOX_TRANSITION.test(source)).toBe(false)
  })

  it('the script check finds a width animation and lets a transform animation pass', () => {
    expect(LAYOUT_SCRIPT_ANIMATION.test('el.animate([{ width: `${a}px` }, { width: `${b}px` }], o)')).toBe(true)
    expect(LAYOUT_SCRIPT_ANIMATION.test('el.animate([{ transform: "scaleX(0)" }, { opacity: 1 }])')).toBe(false)
  })
})

/**
 * One shared press (operator ruling 2026-12-21, issue 1409): each button and each surface that a
 * user presses sinks --press-shift, through the .press skin of base.css. UiButton puts the skin on
 * each button, and the primary adds its 97% (issue 817). A press that moves an element anywhere
 * else is a copy of the skin that drifts from it, as the bell copied the press of the top bar.
 */
describe('style rules: one shared press (issue 1409)', () => {
  /** a property that moves an element, with a value other than none */
  const MOVES = /(?:^|[;{\s])(?:transform|translate|scale|rotate|top|right|bottom|left|inset(?:-[a-z-]+)?|margin(?:-[a-z-]+)?)\s*:\s*(?!none\b)[^\s;}][^;}]*/
  const pressMoves = (css: string): string[] =>
    [...withoutCssComments(css).matchAll(/([^{}]+)\{([^{}]*)\}/g)]
      // the ::before or ::after of a pressed surface can move: the surface itself stays
      .filter((m) => m[1]!.split(',').some((sel) => /:active\b/.test(sel) && !/::(before|after)\s*$/.test(sel)) && MOVES.test(m[2]!))
      .map((m) => m[1]!.trim())
  const styles = (rel: string): string => {
    const source = readFileSync(join(SRC, rel), 'utf8')
    if (rel.endsWith('.css')) return source
    if (!rel.endsWith('.vue')) return ''
    return parseSfc(source).descriptor.styles.map((st) => st.content).join('\n')
  }
  const HOMES = ['styles/base.css', 'components/ui/UiButton.vue']

  it('no press moves an element outside base.css and UiButton.vue', () => {
    const hits = walk(SRC)
      .map((p) => relative(SRC, p).split('\\').join('/'))
      .filter((rel) => !HOMES.includes(rel))
      .flatMap((rel) => pressMoves(styles(rel)).map((sel) => `${rel}: ${sel}`))
    expect(hits, `a press of its own; use the .press skin of base.css: ${hits.join(' | ')}`).toEqual([])
  })

  it('the check finds a planted sink and lets a press with no movement pass', () => {
    expect(pressMoves('.x:active {\n  transform: translateY(1px);\n}')).toEqual(['.x:active'])
    expect(pressMoves('.x :deep(.row-link:active) {\n  top: 1px;\n}')).toEqual(['.x :deep(.row-link:active)'])
    expect(pressMoves('@media (prefers-reduced-motion: no-preference) {\n  .x:active {\n    translate: 0 1px;\n  }\n}')).toEqual(['.x:active'])
    expect(pressMoves('.x:has(.y:active) {\n  scale: 0.97;\n}')).toEqual(['.x:has(.y:active)'])
    for (const move of ['margin: 1px 0 -1px', 'left: 1px', 'inset-block-start: 1px', 'rotate: 1deg']) {
      expect({ move, hits: pressMoves(`.x:active {\n  ${move};\n}`) }).toEqual({ move, hits: ['.x:active'] })
    }
    expect(pressMoves('.x:active {\n  background: var(--control-active-bg);\n  padding-top: 2px;\n  border-left: 0;\n}')).toEqual([])
    expect(pressMoves('.x:has(.y:active) {\n  transform: none;\n}')).toEqual([])
    expect(pressMoves('.x:hover {\n  transform: translateY(-1px);\n}')).toEqual([])
    expect(pressMoves('.x:active::after {\n  top: -2px;\n}')).toEqual([])
    expect(pressMoves('.x:active::after, .y:active {\n  top: 1px;\n}')).toHaveLength(1)
  })

  it('base.css holds the skin: the token, the sink, the card that its link covers and reduced motion', () => {
    const tokens = readFileSync(join(SRC, 'styles/tokens.css'), 'utf8')
    expect(tokens).toMatch(/--press-shift: 1px;/)
    const base = withoutCssComments(readFileSync(join(SRC, 'styles/base.css'), 'utf8'))
    // :where() has no specificity: a plain .press comes after .bar-control and would drop its fades
    expect(base).toMatch(/:where\(\.press\),\s*:where\(\.press-card\) \{\s*transition: translate var\(--dur-quick\) var\(--ease-out\);\s*\}/)
    expect(base).not.toMatch(/(?:^|[\s,}])\.press(?:-card)?\s*(?:,[^{}]*)?\{\s*transition:(?!\s*none)/)
    // which surface sinks, with controls inside it, is in row-press.spec.ts
    const sinks = [...base.matchAll(/([^{}]+)\{\s*translate: (0 var\(--press-shift\)|none);\s*\}/g)]
    expect(sinks.map((m) => m[2])).toEqual(['0 var(--press-shift)', 'none'])
    // the reduced-motion rule must win, so it has the same selectors as the rule that sinks
    expect(sinks[1]![1]!.replace(/\s+/g, ' ').trim()).toBe(sinks[0]![1]!.replace(/\s+/g, ' ').trim())
    const reduced = /@media \(prefers-reduced-motion: reduce\) \{\s*\.press,[\s\S]*?\n\}/.exec(base)?.[0] ?? ''
    expect(reduced).toContain('transition: none;')
    expect(reduced).toMatch(/\{\s*translate: none;\s*\}/)
  })

  it('UiButton puts the skin on each button, and its own transitions keep translate', () => {
    const sfc = parseSfc(readFileSync(join(SRC, 'components/ui/UiButton.vue'), 'utf8')).descriptor
    expect(sfc.template!.content).toMatch(/class="ui-btn press"/)
    const css = withoutCssComments(sfc.styles.map((st) => st.content).join('\n'))
    // a transition list of its own replaces the one of the skin, so each list names translate
    const lists = [...css.matchAll(/transition:([^;]+);/g)].map((m) => m[1]!).filter((l) => l.trim() !== 'none')
    expect(lists.length).toBeGreaterThan(1)
    for (const list of lists.filter((l) => !/^\s*opacity\b/.test(l))) expect(list).toMatch(/\btranslate var\(--dur-quick\) var\(--ease-out\)/)
    // the primary adds the 97% only: the sink is the skin, so a translateY here would make it 2px
    expect(css).toMatch(/\.ui-btn--primary:active:not\(:disabled\) \{\s*transform: scale\(0\.97\);\s*\}/)
    expect(css).not.toMatch(/translateY/)
  })
})

/**
 * One skeleton pulse (issue 481): `.skel` + `@keyframes skel-shimmer` live in base.css and
 * `UiSkeleton` composes them. The pulse had been re-declared in 18 files under 8 keyframe names
 * before anyone counted, so a view that grows its own shimmer fails here instead of drifting.
 */
describe('style rules — one shared skeleton pulse', () => {
  it('no shimmer keyframes outside base.css', () => {
    const hits = walk(SRC)
      .map((p) => relative(SRC, p).split('\\').join('/'))
      .filter((rel) => rel !== 'styles/base.css')
      .filter((rel) => /@keyframes\s+[\w-]*shimmer\b/.test(readFileSync(join(SRC, rel), 'utf8')))
    expect(
      hits,
      `skeleton pulse(s) outside base.css — compose UiSkeleton instead: ${hits.join(', ')}`,
    ).toEqual([])
  })
})

/**
 * One set of shared skins (issue 765): `.set-flush`, `.modal-error`, `.confirm-copy` and the
 * system line `.sys-line` with its `.sys-icon` live in base.css. Each had been copied into three
 * to five views, panels, dialogs and banners, some under other names, so a component whose styles
 * define its own copy fails here instead of drifting. The text box `.set-input` and the dropdown
 * `.set-select` joined them (issue 1050): the box had four copies, the dropdown two, and the
 * `.fld` box three, which is gone. The search box `.search-box` and its rail card `.facet-search`
 * joined too (issue 1053). The wide controls of the slate top bar wear `.bar-control` (issue 1347).
 * Only style rules count: comments, templates and scripts are not read.
 */
describe('style rules: one shared set of skins', () => {
  it('no skin defined outside base.css', () => {
    const skin = /\.(set-flush|modal-error|confirm-copy|sys-line|sys-icon|set-input|set-select|search-box|facet-search|fld|bar-control)(?![\w-])[^{};]*\{/
    const styles = (rel: string): string => {
      const source = readFileSync(join(SRC, rel), 'utf8')
      if (rel.endsWith('.css')) return source
      if (!rel.endsWith('.vue')) return ''
      return parseSfc(source).descriptor.styles.map((s) => s.content).join('\n')
    }
    const hits = walk(SRC)
      .map((p) => relative(SRC, p).split('\\').join('/'))
      .filter((rel) => rel !== 'styles/base.css')
      .filter((rel) => skin.test(withoutCssComments(styles(rel))))
    expect(hits, `skin(s) redefined outside base.css: ${hits.join(', ')}`).toEqual([])
  })

  it('a kit box that holds its own input takes the coral line while that input has focus (issue 1140)', () => {
    const css = readFileSync(join(SRC, 'styles/base.css'), 'utf8')
    const at = css.indexOf('\n.set-input:focus-within {')
    expect(at).toBeGreaterThan(-1)
    expect(css.slice(at, css.indexOf('}', at))).toContain('border-color: var(--coral);')
  })
})

/**
 * One shared card, card heading, menu panel and error text (issue 1181). base.css holds the
 * values that were equal in every component copy: 12 files had the card frame, 12 the heading, 4
 * the menu panel. A component style can add to one of these rules (its padding, its side). It
 * must not set a property again that the shared rule sets, because a copy hides a later change
 * of the shared value. The property list comes from base.css, so a new shared value is covered
 * with no change here. Only a rule with exactly one of these selectors counts. Issue 1190 added
 * the data cell, the empty table line and the screen head with its actions, issue 1197 the
 * chart strips, and issue 1214 the line under a cut list and the line of an empty list.
 */
const SHARED_RULES = [
  '.card', '.card-head', '.card-head h2', '.skel-pad', '.dd-menu', '.dd-head', '.load-error',
  // the table and screen-head rules that components set again (issue 1190)
  '.mono-cell', '.empty-row', '.screen-head', '.head-actions',
  // the rules that moved out of the components to base.css (issue 1190). `.facet-row` also takes
  // `transition` from the shared control hover list of base.css, so a component copy of its
  // transition fails too.
  '.stack', '.scope-src', '.row-actions',
  '.facet-row', '.facet-row:hover', '.facet-check', '.facet-on .facet-check', '.facet-on',
  '.panel-band', '.first-run', '.first-run h2',
  // the chart strips above a table (issue 1197)
  '.ingest-lens', '.il-quiet', '.il-head', '.il-title', '.il-sub', '.il-sub b', '.il-empty',
  '.ingest-lens > .skel-gap',
  // the band of joined strips, Scan ingest above another strip (issue 1292)
  '.lens-stack', '.lens-stack > .ingest-lens', '.lens-stack > .ingest-lens:first-child',
  '.lens-stack > .ingest-lens:last-child', '.lens-stack > .ingest-lens + .ingest-lens',
  // the line under a cut list and the line of an empty list (issue 1214)
  '.cap-note', '.empty-note',
  // the menu panel with the dark head of a window: the popover edge, no border line (issue 1240)
  '.dd-menu--band',
]

/**
 * The size that a component may give a shared rule, with its own value (operator ruling of
 * 2026-11-14, issue 1190): an empty table row keeps its own padding, and a screen head its own
 * space under it. The other properties of the rule stay shared.
 */
const FREE_PROPERTIES = new Map([
  ['.empty-row', ['padding']],
  ['.screen-head', ['margin-bottom']],
])

/** The properties that each rule of `css` sets, by its exact selector. */
function ruleProperties(css: string): Map<string, Set<string>> {
  const found = new Map<string, Set<string>>()
  // its own comment strip: this runs while the file loads, before `withoutCssComments` exists
  for (const m of css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const properties = [...(m[2] ?? '').matchAll(/(?:^|;)\s*([a-z-]+)\s*:/g)].map((d) => d[1] ?? '')
    for (const selector of (m[1] ?? '').split(',').map((s) => s.trim().replace(/\s+/g, ' '))) {
      const set = found.get(selector) ?? new Set<string>()
      for (const property of properties) set.add(property)
      found.set(selector, set)
    }
  }
  return found
}

/** `selector: property` for each shared property that `css` sets again. */
function sharedRuleCopies(css: string, shared: Map<string, Set<string>>): string[] {
  const hits: string[] = []
  for (const [selector, properties] of ruleProperties(css))
    for (const property of properties)
      if (shared.get(selector)?.has(property)) hits.push(`${selector}: ${property}`)
  return hits
}

describe('style rules: one shared card, menu panel and error text', () => {
  const all = ruleProperties(readFileSync(join(SRC, 'styles/base.css'), 'utf8'))
  const shared = new Map(
    SHARED_RULES.map((selector) => {
      const free = FREE_PROPERTIES.get(selector) ?? []
      return [selector, new Set([...(all.get(selector) ?? [])].filter((p) => !free.includes(p)))]
    }),
  )

  /** A copy that is a real difference, with its reason. */
  const RULED = new Map([
    // this card sets its failure line in the text color, not in the error color
    ['components/settings/RetiredClustersCard.vue', ['.load-error: color']],
    // the first-run text of the image page sits in a card and keeps 16px from its sides (operator,
    // 2026-11-15, issue 1190)
    ['views/ImageDetailView.vue', ['.first-run: padding']],
  ])

  const copies = (rel: string): string[] => {
    const styles = parseSfc(readFileSync(join(SRC, rel), 'utf8')).descriptor.styles
    return sharedRuleCopies(styles.map((s) => s.content).join('\n'), shared)
  }
  const files = walk(SRC)
    .map((p) => relative(SRC, p).split('\\').join('/'))
    .filter((rel) => rel.endsWith('.vue'))

  it('base.css has each shared rule', () => {
    for (const selector of SHARED_RULES)
      expect(shared.get(selector)?.size, `${selector} is not in base.css`).toBeGreaterThan(0)
  })

  it('a menu panel keeps its line, and the menu with the dark head of a window has the popover edge (issue 1240)', () => {
    expect(all.get('.dd-menu')).toContain('border')
    const band = readFileSync(join(SRC, 'styles/base.css'), 'utf8').match(/\n\.dd-menu--band \{([^}]*)\}/)?.[1] ?? ''
    expect(band).toMatch(/border: 0;/)
    expect(band).toMatch(/box-shadow: none;/)
    expect(band).toMatch(/filter: var\(--pop-drop\);/)
  })

  it('no component sets a shared property again', () => {
    const hits = files.flatMap((rel) =>
      copies(rel)
        .filter((hit) => !RULED.get(rel)?.includes(hit))
        .map((hit) => `${rel} → ${hit}`),
    )
    expect(hits, `set again outside base.css (issues 1181, 1190, 1197, 1214): ${hits.join('; ')}`).toEqual([])
  })

  it('each ruled exception is real, not a stale entry', () => {
    for (const [rel, ruled] of RULED) expect(copies(rel)).toEqual(expect.arrayContaining(ruled))
  })

  it('the check finds a planted copy and lets an addition pass', () => {
    const planted = '.card { background: var(--card); padding: 4px; }\n.x,\n.card-head   h2 { margin: 0; }'
    expect(sharedRuleCopies(planted, shared)).toEqual(['.card: background', '.card-head h2: margin'])
    const addition = '/* .card { border: 0; } */ .card { padding: 4px; } .card-head.dark { gap: 0; } .rail .load-error { color: red; }'
    expect(sharedRuleCopies(addition, shared)).toEqual([])
  })

  it('a component leaves the color of a strong cell to base.css (issue 1190)', () => {
    const strongColor = (css: string) => (ruleProperties(css).get('.strong')?.has('color') ? ['.strong: color'] : [])
    expect(all.get('.tbl td.strong')?.has('color')).toBe(true)
    const hits = files.filter((rel) =>
      strongColor(parseSfc(readFileSync(join(SRC, rel), 'utf8')).descriptor.styles.map((s) => s.content).join('\n')).length,
    )
    expect(hits, `a .strong color outside base.css: ${hits.join(', ')}`).toEqual([])
    expect(strongColor('.strong { font-weight: 700; color: var(--ink); }')).toEqual(['.strong: color'])
    expect(strongColor('.strong { font-weight: 700; }')).toEqual([])
  })

  it('each free property is a property of its shared rule in base.css', () => {
    for (const [selector, free] of FREE_PROPERTIES)
      for (const property of free) expect(all.get(selector)?.has(property), `${selector}: ${property}`).toBe(true)
  })

  it('the check finds a planted copy of each rule of issue 1190 and lets a free size pass', () => {
    const planted = [
      '.mono-cell { font-family: var(--font-mono); }',
      '.empty-row { color: var(--soft); text-align: center; }',
      '.screen-head { display: flex; align-items: flex-start; justify-content: space-between; }',
      '.head-actions { display: flex; flex: none; align-items: center; gap: 10px; }',
    ].join('\n')
    expect(sharedRuleCopies(planted, shared)).toEqual([
      '.mono-cell: font-family', '.empty-row: color', '.empty-row: text-align',
      '.screen-head: display', '.screen-head: align-items', '.screen-head: justify-content',
      '.head-actions: display', '.head-actions: align-items', '.head-actions: gap',
    ])
    const sizes = '.empty-row { padding: 34px 12px; }\n.screen-head { gap: 16px; margin-bottom: 18px; }'
    expect(sharedRuleCopies(sizes, shared)).toEqual([])
  })

  it('every filter row hovers in the wash of the other controls (operator, 2026-11-15, issue 1190)', () => {
    const css = readFileSync(join(SRC, 'styles/base.css'), 'utf8')
    const at = css.indexOf('\n.facet-row:hover {')
    expect(at).toBeGreaterThan(-1)
    expect(css.slice(at, css.indexOf('}', at))).toContain('background: var(--control-hover-bg);')
  })

  it('the check finds a planted copy of each rule that moved to base.css (issue 1190)', () => {
    const planted = [
      '.stack { display: flex; flex-direction: column; gap: 14px; }',
      '.fam-why-note,\n.scope-src { margin: 10px 0 2px; font-size: var(--text-sm); color: var(--soft); }',
      '.row-actions { display: inline-flex; gap: 6px; }',
      '.facet-row { border: 0; padding: 5px 8px; cursor: default; }',
      '.facet-row:hover { background: var(--panel); }',
      '.facet-check { width: 14px; }',
      '.facet-on .facet-check { background: var(--coral); }',
      '.facet-on { font-weight: 500; }',
      '.panel-band { background: var(--table-head-bg); text-transform: uppercase; }',
      '.first-run { padding: 48px 0; color: var(--soft); }',
      '.first-run h2 { margin: 0 0 6px; }',
    ].join('\n')
    expect(sharedRuleCopies(planted, shared)).toEqual([
      '.stack: display', '.stack: flex-direction', '.stack: gap',
      '.scope-src: margin', '.scope-src: font-size', '.scope-src: color',
      '.row-actions: display', '.row-actions: gap',
      '.facet-row: border', '.facet-row: padding', '.facet-row: cursor',
      '.facet-row:hover: background', '.facet-check: width',
      '.facet-on .facet-check: background', '.facet-on: font-weight',
      '.panel-band: background', '.panel-band: text-transform',
      '.first-run: padding', '.first-run: color', '.first-run h2: margin',
    ])
  })

  it('the check finds a planted copy of each chart strip rule and lets an addition pass (issue 1197)', () => {
    const planted = [
      '.ingest-lens { flex: 1 1 auto; background: var(--card); padding: 10px 14px 4px; }',
      '.il-quiet { border-color: var(--hist-line); }',
      '.il-head { gap: 8px; }',
      '.il-title { flex: none; text-transform: uppercase; }',
      '.il-sub { white-space: nowrap; color: var(--ink); }',
      '.il-sub b { font-weight: 700; }',
      '.il-empty { margin: auto 0; font-size: var(--text-body); }',
      '.ingest-lens > .skel-gap { margin-bottom: 6px; }',
    ].join('\n')
    expect(sharedRuleCopies(planted, shared)).toEqual([
      '.ingest-lens: background', '.ingest-lens: padding', '.il-quiet: border-color', '.il-head: gap',
      '.il-title: text-transform', '.il-sub: color', '.il-sub b: font-weight', '.il-empty: margin',
      '.il-empty: font-size',
      '.ingest-lens > .skel-gap: margin-bottom',
    ])
    // what a strip adds: how it fills its row and how its line wraps
    const additions = '.ingest-lens { flex: 1 1 auto; }\n.il-sub { white-space: nowrap; overflow: hidden; }'
    expect(sharedRuleCopies(additions, shared)).toEqual([])
    // the empty text of all four strips has one margin and one weight (issue 1245, option B)
    expect(sharedRuleCopies('.il-empty { margin: 0; font-weight: 400; }', shared)).toEqual([
      '.il-empty: margin',
      '.il-empty: font-weight',
    ])
  })

  it('the band of joined strips does not clip, so a hover box shows whole (issue 1292)', () => {
    // overflow: hidden on the band cut the top of the hover box of its first strip. A clip in a
    // component style counts too: the band was a scoped rule of Scanner status before.
    // the property names that can clip: `overflow-wrap` and a `contain` without paint do not, but
    // the property list holds names only, so `contain` counts whatever its value
    const clips = (props: Set<string>) =>
      [...props].filter((p) => /^overflow(-[xy])?$/.test(p) || p === 'clip-path' || p === 'contain')
    expect(clips(all.get('.lens-stack') ?? new Set())).toEqual([])
    const scoped = files.flatMap((rel) =>
      [...ruleProperties(parseSfc(readFileSync(join(SRC, rel), 'utf8')).descriptor.styles.map((st) => st.content).join('\n'))]
        // a rule whose subject is the band, not a strip or a text inside it
        .filter(([selector]) => selector.endsWith('.lens-stack'))
        .flatMap(([selector, props]) => clips(props).map((p) => `${rel} → ${selector}: ${p}`)),
    )
    expect(scoped).toEqual([])
    // with no clip, each strip rounds the outer corners of the band itself
    expect(all.get('.lens-stack > .ingest-lens:first-child')).toEqual(
      new Set(['border-bottom', 'border-top-left-radius', 'border-top-right-radius']),
    )
    expect(all.get('.lens-stack > .ingest-lens:last-child')).toEqual(
      new Set(['border-bottom-left-radius', 'border-bottom-right-radius']),
    )
  })

  it('the check finds a planted copy of the band rules (issue 1292)', () => {
    // the shape the Scanner status page had before the band moved to base.css
    const planted = [
      '.lens-stack { display: flex; gap: 6px; border: 1px solid var(--line); overflow: hidden; }',
      '.lens-stack > .ingest-lens { border: 0; box-shadow: none; }',
      '.lens-stack > .ingest-lens + .ingest-lens { border-top: 1px solid var(--line); }',
    ].join('\n')
    expect(sharedRuleCopies(planted, shared)).toEqual([
      '.lens-stack: display', '.lens-stack: gap', '.lens-stack: border',
      '.lens-stack > .ingest-lens: border', '.lens-stack > .ingest-lens: box-shadow',
      '.lens-stack > .ingest-lens + .ingest-lens: border-top',
    ])
  })

  it('the check finds a planted copy of each note line and lets a margin pass (issue 1214)', () => {
    // the shape the Settings token pages had: one grouped rule, then the size of the cut note
    const planted = '.empty-note,\n.cap-note { margin: 14px 0 8px; color: var(--soft); }\n.cap-note { font-size: var(--text-sm); }'
    expect(sharedRuleCopies(planted, shared)).toEqual(['.empty-note: color', '.cap-note: color', '.cap-note: font-size'])
    // what each place keeps: its margin, and the line height of the Retired clusters card
    const margins = '.cap-note { margin: 10px 0 0; }\n.load-error,\n.empty-note { margin: 2px 0; line-height: 1.5; }'
    expect(sharedRuleCopies(margins, shared)).toEqual([])
  })
})

/**
 * "Never same-hue text on its own tint" (DESIGN.md §2, operator ruling 2026-07-09; bitten twice
 * by 2026-07-10): a rule block that pairs `color: var(--X-fg)` with `background: var(--X-bg)`
 * of the SAME hue family ships low-contrast prose. Chips/tags are the ruled exception (short
 * bold data labels with gate-tested pairs) — they live in components/chips/ or match a chip
 * selector below.
 */
const CHIP_EXEMPT = [/^components\/chips\//]
const CHIP_SELECTOR =
  // chip-class: short bold data labels with gate-tested pairs, plus the sidebar's own dark ramp
  // (incl. the table-head band — B2 ruling 2026-07-16: slate2 + parchment, ~10:1 — the
  // triage-panel head that joined the same band per the 2026-07-17 ruling, and the inspector
  // cards' panel-band that joined it 2026-07-18, and the badge of a saved card that says who can
  // see the item, ruled 2026-10-29 in issue 1004, and the window head that joined the band the
  // same day in issue 1049, and the head of the Triage panel of "Note and more…", ruled dark blue
  // as the head of a window on 2026-11-16 in issue 1205, and the head of the package menu, ruled
  // dark blue the same day, issue 1205 S1)
  /\.(time-range-hist|kev-tag|kev-lg|both-tag|state-opt-on|vm-fp|vm-ne|side-item|tbl|triage-head|so-head|modal-head|pop-head--band|pk-head|card-head|assignee-none|panel-band|vc-badge)\b/

/**
 * A note in a table head is head text (issue 1205, option C on built pictures, 2026-11-14): it
 * joins the name after " · " in the head color, 9.25:1 on the slate band. The note of its own,
 * `.th-note`, was `--soft` on that band, 2.19:1, under the AA floor. A source that brings the
 * note back as a class fails here.
 */
const HEAD_NOTE = /\bth-note\b/
const headNoteHits = (files: Record<string, string>) =>
  Object.entries(files)
    .filter(([, text]) => HEAD_NOTE.test(text))
    .map(([rel]) => rel)

describe('style rules: a note in a table head is head text (issue 1205)', () => {
  it('no source has a th-note, in a template or a style rule', () => {
    const files = Object.fromEntries(
      walk(SRC).map((p) => [relative(SRC, p).split('\\').join('/'), readFileSync(p, 'utf8')]),
    )
    expect(headNoteHits(files), 'a head note is text after " · ", not an element of its own').toEqual([])
  })

  it('the check finds a planted note, in markup and in a rule, and lets head text pass', () => {
    expect(
      headNoteHits({
        'a.vue': '<span>EPSS<span class="th-note">via Grype</span></span>',
        'b.css': '.th-note { color: var(--soft); }',
        'c.vue': '<span>EPSS · via Grype</span>',
      }),
    ).toEqual(['a.vue', 'b.css'])
  })
})

describe('style rules — no same-hue text on its own tint', () => {
  const files = walk(SRC)
    .map((p) => relative(SRC, p).split('\\').join('/'))
    .filter((rel) => /\.(vue|css)$/.test(rel) && !SANCTIONED.has(rel))
    .filter((rel) => !CHIP_EXEMPT.some((re) => re.test(rel)))

  it('prose on a tinted panel uses --ink; the hue stays in icon/border/background', () => {
    const hits: string[] = []
    for (const rel of files) {
      const css = readFileSync(join(SRC, rel), 'utf8')
      // each rule block: selector { declarations }
      for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
        const selector = m[1] ?? ''
        const body = m[2] ?? ''
        if (CHIP_SELECTOR.test(selector)) continue
        const fg = body.match(/color:\s*var\(--([a-z0-9-]+)-fg\)/)
        const bg = body.match(/background(?:-color)?:\s*var\(--([a-z0-9-]+)-bg\)/)
        if (fg && bg && fg[1] === bg[1]) hits.push(`${rel} → ${selector.trim().split('\n').pop()}`)
      }
    }
    expect(
      hits,
      `same-hue fg/bg pair(s) — prose on a tint is var(--ink), hue goes to icon/border/bg (DESIGN.md §2): ${hits.join('; ')}`,
    ).toEqual([])
  })
})

/**
 * No em dashes in anything the app can show (issue 652; operator ruling 2026-10-01: every string
 * literal, developer messages included, because visible copy can't be told apart from developer
 * text mechanically). Code comments are exempt. A real parser finds the copy: Vue's for template
 * text, attributes and expressions, TypeScript's for string and template literals, so a dash in a
 * comment never trips it and a dash in a `:title` binding never slips past.
 */
const EM_DASH = '\u2014'

/** Vue template AST node types (compiler-core's NodeTypes, which compiler-sfc doesn't re-export). */
const TEXT = 2
const INTERPOLATION = 5
const ATTRIBUTE = 6
const DIRECTIVE = 7

interface TplNode {
  type: number
  content?: string | { content: string; loc: { start: { offset: number } } }
  loc: { start: { offset: number } }
  props?: { type: number; name: string; value?: { content: string }; exp?: { content: string; loc: { start: { offset: number } } }; loc: { start: { offset: number } } }[]
  children?: TplNode[]
}

interface EmDashHit {
  line: number
  where: 'template text' | 'template attribute' | 'template expression' | 'string' | 'css'
}

const lineAt = (source: string, offset: number) => source.slice(0, offset).split('\n').length

function scanCode(code: string, offset: number, source: string, where: EmDashHit['where'], hits: EmDashHit[]) {
  const sf = ts.createSourceFile('scan.ts', code, ts.ScriptTarget.Latest, true)
  const visit = (node: ts.Node) => {
    const literal =
      ts.isStringLiteralLike(node) ||
      node.kind === ts.SyntaxKind.TemplateHead ||
      node.kind === ts.SyntaxKind.TemplateMiddle ||
      node.kind === ts.SyntaxKind.TemplateTail
    if (literal && node.getText(sf).includes(EM_DASH))
      hits.push({ line: lineAt(source, offset + node.getStart(sf)), where })
    ts.forEachChild(node, visit)
  }
  visit(sf)
}

function scanTemplate(node: TplNode, source: string, hits: EmDashHit[]) {
  if (node.type === TEXT && typeof node.content === 'string' && node.content.includes(EM_DASH))
    hits.push({ line: lineAt(source, node.loc.start.offset), where: 'template text' })
  if (node.type === INTERPOLATION && typeof node.content === 'object')
    scanCode(node.content.content, node.content.loc.start.offset, source, 'template expression', hits)
  for (const prop of node.props ?? []) {
    if (prop.type === ATTRIBUTE && prop.value?.content.includes(EM_DASH))
      hits.push({ line: lineAt(source, prop.loc.start.offset), where: 'template attribute' })
    if (prop.type === DIRECTIVE && prop.exp)
      scanCode(prop.exp.content, prop.exp.loc.start.offset, source, 'template expression', hits)
  }
  for (const child of node.children ?? []) scanTemplate(child, source, hits)
}

/** Every em dash in `source` outside a comment, by line. */
function emDashes(source: string, kind: 'vue' | 'ts' | 'css'): EmDashHit[] {
  const hits: EmDashHit[] = []
  if (kind === 'ts') scanCode(source, 0, source, 'string', hits)
  if (kind === 'css' && withoutCssComments(source).includes(EM_DASH)) hits.push({ line: 0, where: 'css' })
  if (kind === 'vue') {
    const { descriptor } = parseSfc(source)
    const tpl = descriptor.template
    // the template AST's offsets already count from the start of the file
    if (tpl?.ast) scanTemplate(tpl.ast as unknown as TplNode, source, hits)
    for (const block of [descriptor.script, descriptor.scriptSetup])
      if (block) scanCode(block.content, block.loc.start.offset, source, 'string', hits)
    for (const style of descriptor.styles)
      if (withoutCssComments(style.content).includes(EM_DASH))
        hits.push({ line: lineAt(source, style.loc.start.offset), where: 'css' })
  }
  return hits
}

describe('style rules: the em-dash scanner itself', () => {
  const D = EM_DASH
  it('finds an em dash in template text, attributes, expressions and script strings', () => {
    const vue = [
      '<template>',
      `  <p title="a ${D} b">c ${D} d</p>`,
      `  <i :title="'e ${D} f'">{{ \`g ${D} \${h}\` }}</i>`,
      '</template>',
      '<script setup lang="ts">',
      `const s = 'i ${D} j'`,
      '</script>',
    ].join('\n')
    expect(emDashes(vue, 'vue').map((h) => `${h.line} ${h.where}`)).toEqual([
      '2 template attribute',
      '2 template text',
      '3 template expression',
      '3 template expression',
      '6 string',
    ])
  })

  it('ignores every kind of comment', () => {
    const vue = [
      '<template>',
      `  <!-- a ${D} b --><p>plain</p>`,
      '</template>',
      '<script setup lang="ts">',
      `// c ${D} d`,
      `/* e ${D} f */ const s = 'plain'`,
      '</script>',
      `<style scoped>/* g ${D} h */ .x { color: red; }</style>`,
    ].join('\n')
    expect(emDashes(vue, 'vue')).toEqual([])
    expect(emDashes(`// a ${D} b\nconst s = \`c\` /* d ${D} e */`, 'ts')).toEqual([])
    expect(emDashes(`/* a ${D} b */ .x {}`, 'css')).toEqual([])
  })

  it('finds an em dash in a .ts string and in CSS content outside comments', () => {
    expect(emDashes(`const a = 1\nconst m = "x ${D} y"`, 'ts')).toEqual([{ line: 2, where: 'string' }])
    expect(emDashes(`.x::after { content: '${D}'; }`, 'css')).toEqual([{ line: 0, where: 'css' }])
  })
})

/** Known pre-existing violations. May only shrink. */
const EM_DASH_BASELINE = new Set<string>([])

describe('style rules: no em dashes in copy', () => {
  const offenders = walk(SRC)
    .map((p) => relative(SRC, p).split('\\').join('/'))
    .map((rel) => {
      const kind = rel.endsWith('.vue') ? 'vue' : rel.endsWith('.ts') ? 'ts' : 'css'
      return { rel, hits: emDashes(readFileSync(join(SRC, rel), 'utf8'), kind) }
    })
    .filter((f) => f.hits.length > 0)

  it('no em dash outside a comment: use a colon, a full stop or a comma', () => {
    const added = offenders
      .filter((f) => !EM_DASH_BASELINE.has(f.rel))
      .map((f) => `${f.rel}:${f.hits.map((h) => h.line).join(',')}`)
    expect(added, `em dash(es) in copy (issue 652): ${added.join('; ')}`).toEqual([])
  })

  it('baseline only shrinks (remove swept files)', () => {
    const names = offenders.map((f) => f.rel)
    const stale = [...EM_DASH_BASELINE].filter((f) => !names.includes(f))
    expect(stale, `swept, delete from EM_DASH_BASELINE: ${stale.join(', ')}`).toEqual([])
  })
})

/**
 * Motion of clip-path is a ruled exception of one motion (issue 1240, decision 5, operator
 * 2026-11-17): the genie of the four popovers, `@keyframes pour` in base.css. DESIGN.md §5 allows
 * transform and opacity, so any other keyframes, transition or `element.animate()` that moves
 * clip-path fails here. `transition: all` fails too, because it moves clip-path with the rest.
 */
const CLIP_MOTION_ALLOWED = 'styles/base.css @keyframes pour'
function clipMotions(rel: string, css: string): string[] {
  const hits: string[] = []
  const bare = css.replace(/\/\*[\s\S]*?\*\//g, '')
  for (const m of bare.matchAll(/@keyframes\s+([\w-]+)\s*\{((?:[^{}]*\{[^{}]*\})*[^{}]*)\}/g))
    if (/clip-path\s*:/.test(m[2] ?? '')) hits.push(`${rel} @keyframes ${m[1]}`)
  for (const m of bare.matchAll(/transition(?:-property)?\s*:[^;}]*/g))
    if (/clip-path|\ball\b/.test(m[0])) hits.push(`${rel} ${m[0].trim()}`)
  return hits
}

describe('style rules: clip-path moves only in the genie motion (issue 1240)', () => {
  const all = walk(SRC)
    .map((p) => relative(SRC, p).split('\\').join('/'))
    .filter((rel) => rel.endsWith('.css') || rel.endsWith('.vue'))
    .flatMap((rel) => {
      const source = readFileSync(join(SRC, rel), 'utf8')
      const css = rel.endsWith('.css') ? source : parseSfc(source).descriptor.styles.map((s) => s.content).join('\n')
      return clipMotions(rel, css)
    })

  it('the one motion of clip-path is the genie of base.css', () => {
    expect(all).toEqual([CLIP_MOTION_ALLOWED])
  })

  it('no script moves clip-path with element.animate()', () => {
    const hits = walk(SRC)
      .map((p) => relative(SRC, p).split('\\').join('/'))
      .filter((rel) => /\.(ts|vue)$/.test(rel))
      .filter((rel) => /\.animate\([\s\S]{0,400}?\bclipPath\b/.test(readFileSync(join(SRC, rel), 'utf8')))
    expect(hits).toEqual([])
  })

  it('the check finds a clip-path in other keyframes and in a transition', () => {
    expect(clipMotions('x.vue', '@keyframes grow { from { clip-path: inset(50%); } }')).toEqual(['x.vue @keyframes grow'])
    expect(clipMotions('x.vue', '.a { transition: clip-path 0.2s; }')).toEqual(['x.vue transition: clip-path 0.2s'])
    expect(clipMotions('x.vue', '@keyframes fade { from { opacity: 0; } }')).toEqual([])
  })
})

/**
 * Reduced motion (issue 1245): each rule of base.css that sets a transition has a reduced-motion
 * rule for the same selector that sets `transition: none`. `.facet-check` and six other controls
 * kept their fades with reduced motion on.
 */
describe('base.css: reduced motion stops every transition', () => {
  type Block = { prelude: string; body: string }
  const blocks = (css: string): Block[] => {
    const out: Block[] = []
    let depth = 0
    let start = 0
    let open = 0
    for (let i = 0; i < css.length; i++) {
      if (css[i] === '{') {
        if (depth === 0) open = i
        depth++
      } else if (css[i] === '}') {
        depth--
        if (depth === 0) {
          out.push({ prelude: css.slice(start, open).trim(), body: css.slice(open + 1, i) })
          start = i + 1
        }
      } else if (css[i] === ';' && depth === 0) start = i + 1
    }
    return out
  }
  const selectors = (prelude: string) =>
    prelude.split(',').map((s) => s.replace(/\s+/g, ' ').trim().replace(/^:where\((\.[\w-]+)\)$/, '$1'))

  it('each selector with a transition has transition: none under reduced motion', () => {
    const css = readFileSync(join(SRC, 'styles/base.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
    const moving = new Set<string>()
    const calm = new Set<string>()
    const rules = (list: Block[], reduced: boolean) => {
      for (const b of list) {
        if (b.prelude.startsWith('@media')) rules(blocks(b.body), reduced || /prefers-reduced-motion:\s*reduce/.test(b.prelude))
        else if (b.prelude.startsWith('@')) continue
        else if (reduced && /(^|;)\s*transition\s*:\s*none/.test(b.body)) selectors(b.prelude).forEach((s) => calm.add(s))
        else if (!reduced && /(^|;)\s*transition\s*:\s*(?!none)/.test(b.body)) selectors(b.prelude).forEach((s) => moving.add(s))
      }
    }
    rules(blocks(css), false)
    expect(moving.size).toBeGreaterThan(10)
    expect([...moving].filter((s) => !calm.has(s))).toEqual([])
  })
})

/**
 * The font of a button (operator ruling 2026-12-10, issue 1347): a browser gives a button its own
 * default font, so text in a button with no font of its own showed in Arial (the cluster switcher,
 * the filter rows, the numbers strip). base.css gives every button the family of its parent, and
 * only the family, so each component keeps its own size and weight.
 */
describe('base.css: a button takes the font family of its parent', () => {
  const css = readFileSync(join(SRC, 'styles/base.css'), 'utf8')
  const buttonRules = [...css.matchAll(/(?:^|\n)button \{([^}]*)\}/g)].map((m) => m[1]!.trim())

  it('has one rule for the element, with the family only', () => {
    expect(buttonRules).toEqual(['font-family: inherit;'])
  })
})

/**
 * One motion scale (DESIGN.md §4 and §5, operator ruling 2026-12-10, issue 1347): the duration of
 * a transition or an animation is a `--dur-*` token, never a number. A loop (`infinite`), such as
 * the loading pulse and the job sweeps, keeps its own time, and a zero delay is no duration.
 */
const literalTimes = (rel: string, source: string): string[] => {
  const css = rel.endsWith('.vue') ? [...source.matchAll(/<style[\s\S]*?<\/style>/g)].map((m) => m[0]).join('\n') : source
  const hits: string[] = []
  for (const m of css.matchAll(/(?<![\w-])(?:transition|animation)(?:-duration|-delay)?\s*:([^;{}]*);/g)) {
    const value = m[1]!.replace(/\s+/g, ' ').trim()
    // split on the commas between transitions, not on those inside cubic-bezier()
    for (const part of splitTopLevel(value)) {
      if (/\binfinite\b/.test(part)) continue
      for (const t of part.matchAll(/(?<![\w.-])(\d*\.?\d+)(ms|s)\b/g)) {
        if (Number.parseFloat(t[1]!) !== 0) hits.push(`${rel}: ${part.trim()}`)
      }
    }
  }
  return hits
}

describe('style rules: each duration is a motion token', () => {
  it('no transition or animation in src writes its duration as a number', () => {
    const files = walk(SRC).filter((p) => /\.(vue|css)$/.test(p))
    const hits = files.flatMap((p) => literalTimes(relative(SRC, p).split('\\').join('/'), readFileSync(p, 'utf8')))
    expect(hits).toEqual([])
  })

  it('the check finds a planted number and lets a token, a loop and a zero delay pass', () => {
    expect(literalTimes('x.css', '.a { transition: color 0.12s ease-out; }')).toEqual(['x.css: color 0.12s ease-out'])
    expect(literalTimes('x.vue', '<style scoped>\n.a {\n  transition:\n    background 120ms ease,\n    color var(--dur-quick);\n}\n</style>')).toEqual([
      'x.vue: background 120ms ease',
    ])
    expect(literalTimes('x.css', '.a { transition: 0.1s; }')).toEqual(['x.css: 0.1s'])
    expect(literalTimes('x.css', '.a { transition: opacity var(--dur-panel) var(--ease-out); }')).toEqual([])
    expect(literalTimes('x.css', '.a { animation: skel 1.4s ease-in-out infinite; }')).toEqual([])
    expect(literalTimes('x.css', '.a { transition-delay: 0s; }')).toEqual([])
    expect(literalTimes('x.css', '.a { animation: sweep 1.1s cubic-bezier(0.4, 0, 0.6, 1) infinite; }')).toEqual([])
    expect(literalTimes('x.css', '.a { transition: transform 0.2s cubic-bezier(0.4, 0, 0.6, 1); }')).toEqual([
      'x.css: transform 0.2s cubic-bezier(0.4, 0, 0.6, 1)',
    ])
  })
})

/**
 * One motion curve (DESIGN.md §4 and §5, operator ruling Q2 B of 2026-12-10, issue 1347): each
 * part of a transition takes `var(--ease-out)`. A transition that names no curve gets the `ease`
 * of the browser, so it fails too. Animations keep their own curves: the scroll-driven edge of a
 * pinned column is `linear`, and the loops keep theirs.
 */
const curvesOff = (rel: string, source: string): string[] => {
  const css = rel.endsWith('.vue') ? [...source.matchAll(/<style[\s\S]*?<\/style>/g)].map((m) => m[0]).join('\n') : source
  const hits: string[] = []
  for (const m of css.matchAll(/(?<![\w-])transition(-timing-function)?\s*:([^;{}]*);/g)) {
    const value = m[2]!.replace(/\s+/g, ' ').trim()
    if (value === 'none') continue
    for (const part of splitTopLevel(value)) if (!part.includes('var(--ease-out)')) hits.push(`${rel}: ${part}`)
  }
  return hits
}

describe('style rules: each transition takes the curve token', () => {
  it('no transition in src has a curve other than var(--ease-out)', () => {
    const files = walk(SRC).filter((p) => /\.(vue|css)$/.test(p))
    const hits = files.flatMap((p) => curvesOff(relative(SRC, p).split('\\').join('/'), readFileSync(p, 'utf8')))
    expect(hits).toEqual([])
  })

  it('the check finds a keyword curve and a missing curve, and lets the token and none pass', () => {
    expect(curvesOff('x.css', '.a { transition: color var(--dur-quick) ease-out; }')).toEqual(['x.css: color var(--dur-quick) ease-out'])
    expect(curvesOff('x.css', '.a { transition: var(--dur-quick); }')).toEqual(['x.css: var(--dur-quick)'])
    expect(
      curvesOff('x.vue', '<style>\n.a {\n  transition:\n    color var(--dur-quick) var(--ease-out),\n    background var(--dur-quick) ease;\n}\n</style>'),
    ).toEqual(['x.vue: background var(--dur-quick) ease'])
    expect(curvesOff('x.css', '.a { transition: none; }')).toEqual([])
    // the long form of the curve counts too
    expect(curvesOff('x.css', '.a { transition-timing-function: ease; }')).toEqual(['x.css: ease'])
    expect(curvesOff('x.css', '.a { transition-timing-function: var(--ease-out); }')).toEqual([])
  })
})
