/**
 * A table row that opens something sinks with the shared press (issue 1409). A row holds other
 * controls: value buttons, Edit and Revoke. A press of one of them must not sink the row, because
 * the row does not open then. The link of the row does the same as the row, so it sinks the row.
 * jsdom has no pressed state, so the test reads the real selectors of base.css and puts a class in
 * the place of `:active`.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

import { beforeEach, describe, expect, it } from 'vitest'

import { withoutCssComments } from './helpers/css'
import { templateElements, vueFiles } from './helpers/templates'

const SRC = resolve(process.cwd(), 'src')
const base = withoutCssComments(readFileSync(join(SRC, 'styles/base.css'), 'utf8'))

/** the selectors of the rule that sinks a surface, with `.pressed` for `:active` */
const sinkRule = /([^{}]+)\{\s*translate: 0 var\(--press-shift\);\s*\}/.exec(base)?.[1] ?? ''
const sinks = (el: Element) => el.matches(sinkRule.replaceAll(':active', '.pressed'))

/** a press of an element is a press of each of its parents too, as `:active` is */
function press(id: string) {
  document.querySelectorAll('.pressed').forEach((e) => e.classList.remove('pressed'))
  for (let e: Element | null = document.getElementById(id)!; e; e = e.parentElement) e.classList.add('pressed')
}
const sunk = () => [...document.querySelectorAll('[id]')].filter(sinks).map((e) => e.id)

const files = vueFiles().map((rel) => ({ rel, src: readFileSync(join(SRC, rel), 'utf8') }))

describe('a press inside a table row', () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <table><tbody>
        <tr id="row" class="press">
          <td id="cell">text</td>
          <td><a id="row-link" class="row-link">CVE</a></td>
          <td><a id="other-link">docs</a></td>
          <td><span id="value-bar" class="val-act press-stop"><span id="value-button" role="button"></span></span></td>
          <td id="actions" class="press-stop"><button id="edit" class="ui-btn press">Edit</button></td>
        </tr>
        <tr id="plain-row"><td id="plain-cell">text</td></tr>
      </tbody></table>`
  })

  it('a press of a cell or of the link of the row sinks the row', () => {
    press('cell')
    expect(sunk()).toEqual(['row'])
    press('row-link')
    expect(sunk()).toEqual(['row'])
  })

  it('a press of a button sinks the button, not the row', () => {
    press('edit')
    expect(sunk()).toEqual(['edit'])
  })

  it('a press of a value button, of another link or of a cell that opens nothing does not sink the row', () => {
    for (const id of ['value-button', 'value-bar', 'other-link', 'actions']) {
      press(id)
      expect({ id, sunk: sunk() }).toEqual({ id, sunk: [] })
    }
  })

  it('a row that opens nothing does not sink', () => {
    press('plain-cell')
    expect(sunk()).toEqual([])
  })
})

describe('a press inside a card that holds a box', () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <article id="card" class="press-card">
        <a id="name" class="press-card-link">alpha</a>
        <div id="box" class="press-card">
          <a id="total" class="press-card-link">27 findings</a>
          <a id="count" class="row-link press">3</a>
        </div>
      </article>`
  })

  it('sinks one surface: the card, the box or the count', () => {
    press('name')
    expect(sunk()).toEqual(['card'])
    press('total')
    expect(sunk()).toEqual(['box'])
    press('count')
    expect(sunk()).toEqual(['count'])
  })
})

/** The sink takes the first pixel of a surface away from the pointer, and the click is then lost. */
describe('a pressed surface keeps the click on its first pixel', () => {
  const motion = /@media \(prefers-reduced-motion: no-preference\) \{\s*:where\(\.press[\s\S]*?\n\}/.exec(base)?.[0] ?? ''
  const sink = sinkRule.split(/,\s*(?=\.press-card)/)[0]!.trim()

  it('a surface and the cells of a row reach above themselves, for the selector that sinks', () => {
    expect(motion).toContain(`:where(${sink}:not(tr))::before,`)
    expect(motion).toContain(`:where(tr${sink}) > :where(td)::before {`)
    expect(motion).toMatch(/content: '';\s*position: absolute;\s*inset: -2px 0 100%;/)
  })

  it('a value button and the current sidebar item, whose ::before is taken, do it in their own way', () => {
    expect(motion).toMatch(/\.val-act-btn:active::before \{\s*inset: -2px -1px auto;[^}]*background-clip: content-box;/)
    // the mark stays where it is at rest: 3px from the left and 6px from the top, 2px high
    expect(motion).toMatch(/height: 10px;\s*padding: 8px 4px 0;/)
    const side = withoutCssComments(readFileSync(join(SRC, 'components/chrome/SideNav.vue'), 'utf8'))
    expect(side).toMatch(/\.side-item\.router-link-active:active::after \{\s*content: '';\s*position: absolute;\s*inset: -2px 0 100%;/)
  })

  it('a card does it with the ::after of its link', () => {
    expect(motion).toMatch(/\.press-card-link\.press-card-link:active::after \{\s*top: -2px;/)
  })
})

describe('the rows that open something take the press', () => {
  it('a part of a row that stops the click is a .press-stop', () => {
    const stops = files
      .flatMap(({ rel }) => templateElements(rel))
      .filter((e) => /^[a-z]+$/.test(e.tag) && e.stopsClick)
    expect(stops.map((e) => e.file).sort()).toEqual(['components/approvals/ApprovalsTable.vue', 'components/filters/ValueActions.vue'])
    expect(stops.filter((e) => !e.classes.includes('press-stop'))).toEqual([])
  })

  it('each hand-built row with a click handler', () => {
    const rows = files.flatMap(({ rel }) => templateElements(rel)).filter((e) => e.tag === 'tr' && e.events.includes('click'))
    expect(rows.length).toBeGreaterThanOrEqual(5) // guards against a hollow pass
    expect(rows.filter((e) => !e.classes.includes('press')).map((e) => `${e.file}:${e.line}`)).toEqual([])
  })

  it('each grid that sends a row click, and an audit row only when it opens a finding', () => {
    const grids = files.filter(({ src }) => /<DataTable\b/.test(src) && src.includes('@row-click='))
    expect(grids.map(({ rel }) => rel).sort()).toEqual([
      'components/audit/AuditTable.vue',
      'components/findings/FindingsTable.vue',
      'components/images/ImagesTable.vue',
    ])
    for (const { rel, src } of grids) {
      const want = rel.includes('Audit') ? `:row-class="(e: AuditEvent) => (clickable(e) ? 'press' : '')"` : `:row-class="() => 'press'"`
      expect({ rel, has: src.includes(want) }).toEqual({ rel, has: true })
    }
  })

  it('the row keeps the movement in its own transition list', () => {
    const list = /\.tbl-hover\.tbl-hover tbody tr \{\s*transition:([^;]+);/.exec(base)?.[1] ?? ''
    expect(list).toMatch(/\btranslate var\(--dur-quick\) var\(--ease-out\)/)
  })
})
