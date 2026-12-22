import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import {
  CHART_ACCENT,
  CHART_PTYPE_RAMP,
  CHART_SCANNER,
  CHART_SEV,
  CHART_UI,
  SEV_COLOR,
  SEVERITIES,
  STATE_COLOR,
  STATES,
} from '@/styles/tokens'

import { splitTopLevel } from './helpers/topLevel'

const tokensCss = readFileSync(resolve(process.cwd(), 'src/styles/tokens.css'), 'utf8')

describe('severity token map (D46 vocabulary)', () => {
  it('carries exactly the six canonical severities', () => {
    expect(SEVERITIES).toEqual(['critical', 'high', 'medium', 'low', 'negligible', 'unknown'])
  })

  it.each(SEVERITIES)('%s round-trips to CSS custom properties that exist', (sev) => {
    for (const part of ['fg', 'bg', 'line', 'solid'] as const) {
      expect(SEV_COLOR[sev][part]).toBe(`var(--sev-${sev}-${part})`)
      expect(tokensCss).toContain(`--sev-${sev}-${part}:`)
    }
  })

  // language A (2026-07-12): charts have their OWN escalation ramp — the -chart family
  // (critical/high == the solids; the tail recedes). Chips keep -solid.
  it.each(SEVERITIES)('CHART_SEV.%s is pinned to the same hex as the CSS -chart token', (sev) => {
    const m = tokensCss.match(new RegExp(`--sev-${sev}-chart:\\s*(#[0-9a-f]{6})`, 'i'))
    const hex = m?.[1]
    expect(hex, `--sev-${sev}-chart missing from tokens.css`).toBeDefined()
    expect(CHART_SEV[sev].toLowerCase()).toBe(hex!.toLowerCase())
  })

  it.each(['critical', 'high'] as const)('the %s chart hue stays the full-saturation solid', (sev) => {
    const m = tokensCss.match(new RegExp(`--sev-${sev}-solid:\\s*(#[0-9a-f]{6})`, 'i'))
    expect(CHART_SEV[sev].toLowerCase()).toBe(m![1]!.toLowerCase())
  })

  it('negligible is muted, never red (A-1 ruling)', () => {
    const m = tokensCss.match(/--sev-negligible-solid:\s*#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i)
    expect(m).not.toBeNull()
    const [r = 0, g = 0, b = 0] = (m ?? []).slice(1).map((h) => parseInt(h, 16))
    expect(r, 'negligible must not read as red').toBeLessThanOrEqual(g + 16)
    expect(r).toBeLessThanOrEqual(b + 32)
  })
})

describe('chart literals stay pinned to the CSS tokens (M9c)', () => {
  const cssHex = (name: string): string | undefined =>
    tokensCss.match(new RegExp(`${name}:\\s*(#[0-9a-f]{6})`, 'i'))?.[1]?.toLowerCase()

  it('scanner series colors equal --scanner-*-fg', () => {
    expect(CHART_SCANNER.trivy.toLowerCase()).toBe(cssHex('--scanner-trivy-fg'))
    expect(CHART_SCANNER.grype.toLowerCase()).toBe(cssHex('--scanner-grype-fg'))
  })

  it('the activity-lens accent equals --slate2, not --coral (issue 1140, R8)', () => {
    expect(CHART_ACCENT.toLowerCase()).toBe(cssHex('--slate2'))
  })

  it('chart chrome literals equal their named tokens', () => {
    expect(CHART_UI.axisLine.toLowerCase()).toBe(cssHex('--line'))
    expect(CHART_UI.splitLine.toLowerCase()).toBe(cssHex('--line2'))
    expect(CHART_UI.label.toLowerCase()).toBe(cssHex('--soft'))
    expect(CHART_UI.tooltipBg.toLowerCase()).toBe(cssHex('--slate'))
    expect(CHART_UI.tooltipFg.toLowerCase()).toBe(cssHex('--side-brand-fg'))
    expect(CHART_UI.segBorder.toLowerCase()).toBe(cssHex('--card'))
    // the canvas of a chart takes the UI face from here (issue 1347)
    expect(CHART_UI.font).toBe(tokensCss.match(/--font-ui:\s*([^;]+);/)?.[1]?.trim())
  })

  it('the dashed line of a scanner box is --soft at 45% (issue 1347; it follows --soft, issue 1353)', () => {
    const soft = cssHex('--soft') ?? ''
    const rgb = [1, 3, 5].map((i) => parseInt(soft.slice(i, i + 2), 16)).join(', ')
    expect(tokensCss).toContain(`--scanner-box-line: rgba(${rgb}, 0.45);`)
  })

  it('the ptype ramp anchors on --teal (brand-info categorical, never severity)', () => {
    expect(CHART_PTYPE_RAMP[0].toLowerCase()).toBe(cssHex('--teal'))
    expect(CHART_PTYPE_RAMP.length).toBeGreaterThanOrEqual(8) // covers the 8 live ptype buckets
  })
})

/** OKLCH lightness (0 to 1) of a hex: what is left of a colour in grayscale. */
function lightness(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  return 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s
}

describe('colours that must differ without hue (issue 659)', () => {
  const cssHex = (name: string): string => {
    const hex = tokensCss.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, 'i'))?.[1]
    if (!hex) throw new Error(`--${name} is not a hex token in tokens.css`)
    return hex.toLowerCase()
  }
  // under this, two neighbours read as one gray (medium and low were 0.00 apart)
  const STEP = 0.04

  it('the severity chart ramp gets lighter at every level, critical to unknown', () => {
    const ramp = SEVERITIES.map((s) => lightness(CHART_SEV[s]))
    for (let i = 1; i < ramp.length; i++) {
      expect(ramp[i]! - ramp[i - 1]!, `${SEVERITIES[i - 1]} → ${SEVERITIES[i]}`).toBeGreaterThanOrEqual(STEP)
    }
  })

  it('the triage bar segments are a lightness step apart: handled, open, ack, stale', () => {
    const segs = ['triage-seg-handled', 'state-open-solid', 'triage-seg-ack', 'state-stale-line'].map((t) =>
      lightness(cssHex(t)),
    )
    for (let i = 1; i < segs.length; i++) expect(segs[i]! - segs[i - 1]!).toBeGreaterThanOrEqual(0.1)
  })

  it('the healthy and stale dots are a lightness step apart', () => {
    expect(lightness(cssHex('health-ok-dot')) - lightness(cssHex('health-degraded-dot'))).toBeGreaterThanOrEqual(0.1)
  })

  it('no status colour is a copy of a severity colour', () => {
    const all = [...tokensCss.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\b/gi)].map((m) => [m[1]!, m[2]!.toLowerCase()] as const)
    const severity = new Map(all.filter(([n]) => n.startsWith('sev-')).map(([n, hex]) => [hex, n]))
    // --health-down-fg doubles as the app's error-text red in some 25 places; it is the one
    // copy left (critical's fg) and moving it is its own ruling, not a side effect of this test
    const KNOWN = new Set(['health-down-fg'])
    const copies = all
      .filter(([n]) => /^(state|health|sla|triage)-/.test(n) && !KNOWN.has(n) && severity.has(all.find(([x]) => x === n)![1]))
      .map(([n, hex]) => `--${n} = --${severity.get(hex)}`)
    expect(copies).toEqual([])
  })

  it('the caution amber is one set of values, whatever the token is called', () => {
    expect(cssHex('health-degraded-fg')).toBe(cssHex('hist-fg'))
    expect(cssHex('health-degraded-bg')).toBe(cssHex('hist-bg'))
    expect(cssHex('sla-tight-fg')).toBe(cssHex('hist-fg'))
  })
})

/**
 * The layered shadows (DESIGN.md §12 tip 7, operator ruling 2026-12-09, issue 1347): each level
 * has a 1px contact layer, every layer takes the slate hue (the primary's inner top line is white),
 * and the light comes from above, so no layer has a negative y offset.
 */
describe('the layered shadows (issue 1347)', () => {
  const value = (name: string): string => {
    const v = tokensCss.match(new RegExp(`--${name}:\\s*([^;]+);`))?.[1]
    if (!v) throw new Error(`--${name} is missing from tokens.css`)
    return v.replace(/\s+/g, ' ').trim()
  }
  const layers = splitTopLevel
  const BOX = ['shadow', 'shadow-overlay', 'dd-shadow', 'control-edge', 'shadow-primary']
  const SLATE = /^rgb\(22 35 47 \/ \d+%\)$/

  it.each(BOX)('--%s takes only the slate hue, with the light from above', (name) => {
    for (const layer of layers(value(name))) {
      const color = /rgb\([^)]*\)/.exec(layer)?.[0] ?? ''
      const inset = layer.startsWith('inset ')
      // the one inset layer is the light top line of the primary; every other layer is slate
      expect(color, `${name}: ${layer}`).toMatch(inset ? /^rgb\(255 255 255 \/ 14%\)$/ : SLATE)
      const y = Number.parseFloat(layer.replace(/^inset /, '').split(' ')[1] ?? 'NaN')
      expect(y, `${name}: ${layer}`).toBeGreaterThanOrEqual(0)
    }
  })

  it.each(['shadow', 'shadow-overlay', 'dd-shadow'])('--%s starts with a 1px contact ring', (name) => {
    expect(layers(value(name))[0]).toMatch(/^0 0 0 1px rgb\(22 35 47 \/ \d+%\)$/)
  })

  it.each(['shadow', 'shadow-overlay', 'dd-shadow'])('--%s has more than one layer, each further out than the one before', (name) => {
    const blurs = layers(value(name)).map((l) => Number.parseFloat(l.split(' ')[2] ?? 'NaN'))
    expect(blurs.length).toBeGreaterThan(2)
    for (let i = 1; i < blurs.length; i++) expect(blurs[i]!).toBeGreaterThan(blurs[i - 1]!)
  })

  it('the overlay sits higher than the resting level', () => {
    const reach = (name: string) => Math.max(...layers(value(name)).map((l) => Number.parseFloat(l.split(' ')[2] ?? '0')))
    expect(reach('shadow-overlay')).toBeGreaterThan(reach('shadow'))
  })

  it('the control edge keeps its 1px contact edge first, and the primary has its light top line', () => {
    expect(layers(value('control-edge'))[0]).toMatch(/^0 1px 0 rgb\(22 35 47 \/ \d+%\)$/)
    expect(layers(value('shadow-primary'))[0]).toBe('inset 0 1px 0 rgb(255 255 255 / 14%)')
  })

  it('the popover edge is a 1px slate ring and drops under it, in the slate hue', () => {
    const drops = value('pop-drop').match(/drop-shadow\([^()]*\([^)]*\)\)/g) ?? []
    expect(drops.length).toBeGreaterThan(1)
    expect(drops[0]).toMatch(/^drop-shadow\(0 0 1px rgb\(22 35 47 \/ \d+%\)\)$/)
    for (const d of drops) expect(d).toMatch(/rgb\(22 35 47 \/ \d+%\)\)$/)
  })

  it('the fade at the edge of a pinned column is slate', () => {
    expect(value('scroll-edge')).toMatch(SLATE)
  })
})

/**
 * Tip 4, the blue grays (DESIGN.md §12, operator rulings 2026-12-09 and 2026-12-10, issue 1347):
 * the lines take the slate hue at their old lightness. The text and icon grays were already at the
 * slate hue. The warm paper surfaces and the meter track stay warm.
 */
describe('the lines take the slate hue (issue 1347)', () => {
  const hex = (name: string): string => {
    const v = tokensCss.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, 'i'))?.[1]
    if (!v) throw new Error(`--${name} is not a hex token in tokens.css`)
    return v.toLowerCase()
  }
  /** OKLCH chroma and hue of a hex */
  const ch = (h: string): { c: number; h: number } => {
    const [r, g, b] = [1, 3, 5].map((i) => {
      const v = parseInt(h.slice(i, i + 2), 16) / 255
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
    }) as [number, number, number]
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    const A = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s
    const B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s
    return { c: Math.hypot(A, B), h: ((Math.atan2(B, A) * 180) / Math.PI + 360) % 360 }
  }
  const LINES = {
    line: '#dee1e5',
    line2: '#e8ecef',
    'control-hover-line': '#cdd1d4',
    'facet-check-line': '#c6c9cc',
    'fpill-line': '#d2d5d8',
    'add-filter-line': '#a2a6a9',
  }

  it.each(Object.entries(LINES))('--%s is %s, on the slate hue', (name, value) => {
    expect(hex(name)).toBe(value)
    const { c, h } = ch(value)
    expect(c).toBeLessThan(0.01)
    // at chroma 0.006 the rounding to 8-bit hex moves the hue by up to 8 degrees (240 to 255.5)
    expect(Math.abs(h - 247)).toBeLessThan(10)
  })

  it.each(['bg', 'panel', 'meter-track'])('--%s stays warm', (name) => {
    const { c, h } = ch(hex(name))
    expect(c).toBeGreaterThan(0.004)
    expect(h).toBeGreaterThan(40)
    expect(h).toBeLessThan(110)
  })

  it('the PrimeVue surface scale keeps the two lines of tokens.css', () => {
    const preset = readFileSync(resolve(process.cwd(), 'src/theme/preset.ts'), 'utf8')
    expect(preset).toContain(`200: '${LINES.line2}' /* --line2 */`)
    expect(preset).toContain(`300: '${LINES.line}' /* --line */`)
  })
})

describe('state token map', () => {
  it.each(STATES)('%s round-trips to CSS custom properties that exist', (state) => {
    for (const part of ['fg', 'bg', 'line'] as const) {
      expect(STATE_COLOR[state][part]).toBe(`var(--state-${state}-${part})`)
      expect(tokensCss).toContain(`--state-${state}-${part}:`)
    }
  })
})

describe('the arrow of a dropdown', () => {
  it('--select-arrow has the color of --soft: a data URI cannot read the token', () => {
    const soft = /--soft:\s*#([0-9a-f]{6})/i.exec(tokensCss)?.[1]
    const stroke = /--select-arrow:[^;]*?stroke='%23([0-9a-f]{6})'/i.exec(tokensCss)?.[1]
    expect(soft).toBeDefined()
    expect(stroke).toBe(soft)
  })
})
