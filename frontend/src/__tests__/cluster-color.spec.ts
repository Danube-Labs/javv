/**
 * A color for each cluster (issue 1409, operator ruling 2026-12-21, option A3): one of 8 deep tones,
 * picked from the cluster_id. The glyph takes the tone, and the head of a cluster card a band of 10%
 * of it. The checks: the pick, the tokens and the contrast of the text on each tone.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

import { CLUSTER_TONES, clusterTone, clusterToneClass } from '@/lib/clusterColor'

const SRC = join(__dirname, '..')
const tokens = readFileSync(join(SRC, 'styles/tokens.css'), 'utf8')
const base = readFileSync(join(SRC, 'styles/base.css'), 'utf8')
const hex = (name: string): string => {
  const m = new RegExp(`--${name}: (#[0-9a-f]{6});`).exec(tokens)
  if (!m) throw new Error(`--${name} is not a hex token in tokens.css`)
  return m[1]!
}
const rgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16))
const luminance = (c: number[]) => {
  const [r, g, b] = c.map((v) => {
    const s = v / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
const ratio = (a: number[], b: number[]) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}
/** color-mix(in srgb, tone p, card) */
const mix = (tone: number[], p: number, card: number[]) => tone.map((v, i) => Math.round(v * p + card[i]! * (1 - p)))

const ALPHA = '02600464-67b9-407d-b3ce-a2783a99af9e'
const BETA = '20c92e68-e64e-470a-9277-67172f034a94'
const TONES = Array.from({ length: CLUSTER_TONES }, (_, i) => `cluster-${i + 1}`)

describe('clusterTone (pure): the pick', () => {
  it('gives the same tone for the same ID, each time', () => {
    expect(clusterTone(ALPHA)).toBe(clusterTone(ALPHA))
    expect(clusterTone(`${ALPHA}`.slice(0))).toBe(clusterTone(ALPHA))
  })

  it('gives the dev clusters the tones of the pictures: alpha blue, beta umber', () => {
    expect(clusterTone(ALPHA)).toBe(1)
    expect(clusterToneClass(ALPHA)).toBe('cl-tone-1')
    expect(clusterTone(BETA)).toBe(6)
  })

  it('always gives a tone from 1 to 8, and uses each of them', () => {
    const seen = new Set<number>()
    for (let i = 0; i < 400; i++) {
      const t = clusterTone(`c-${i}-${(i * 7919).toString(16)}`)
      expect(t).toBeGreaterThanOrEqual(1)
      expect(t).toBeLessThanOrEqual(CLUSTER_TONES)
      seen.add(t)
    }
    expect(seen.size).toBe(CLUSTER_TONES)
    expect(clusterTone('')).toBeGreaterThanOrEqual(1)
  })
})

describe('the tones and their contrast', () => {
  it('tokens.css has the 8 ruled tones, in the order of the pick', () => {
    expect(TONES.map(hex)).toEqual(['#1f4e79', '#3b3f8f', '#5b3a7a', '#1e5a6b', '#2e5b3c', '#5e4a2c', '#3a4a5c', '#6e2f57'])
  })

  it('base.css has a class for each tone, which sets the tone and its band', () => {
    for (let i = 1; i <= CLUSTER_TONES; i++) {
      expect(base).toMatch(
        new RegExp(
          `\\.cl-tone-${i} \\{\\s*--cl: var\\(--cluster-${i}\\);\\s*--cl-band: var\\(--cluster-${i}-band\\);\\s*--cl-band-line: var\\(--cluster-${i}-band-line\\);\\s*\\}`,
        ),
      )
    }
  })

  it('the band of each tone is 10% of it on the card, and its line 25%', () => {
    for (let i = 1; i <= CLUSTER_TONES; i++) {
      expect(tokens).toContain(`--cluster-${i}-band: color-mix(in srgb, var(--cluster-${i}) 10%, var(--card));`)
      expect(tokens).toContain(`--cluster-${i}-band-line: color-mix(in srgb, var(--cluster-${i}) 25%, var(--card));`)
    }
  })

  it.each(TONES)('the letter of a glyph on %s passes AA with a wide margin', (tone) => {
    expect(ratio(rgb(hex('side-brand-fg')), rgb(hex(tone)))).toBeGreaterThanOrEqual(6.5)
  })

  it.each(TONES)('the text of a card head passes AA on the band of %s', (tone) => {
    const band = mix(rgb(hex(tone)), 0.1, rgb(hex('card')))
    expect(ratio(rgb(hex('soft')), band)).toBeGreaterThanOrEqual(4.5)
    expect(ratio(rgb(hex('ink')), band)).toBeGreaterThanOrEqual(7)
  })

  it('no tone is near a severity color: a tone names a cluster, never a severity', () => {
    // the distance in RGB to the solid of each severity; the closest pair today is 66 (indigo, low)
    const sev = ['critical', 'high', 'medium', 'low', 'negligible', 'unknown']
    for (const tone of TONES) {
      for (const level of sev) {
        const d = Math.hypot(...rgb(hex(tone)).map((v, i) => v - rgb(hex(`sev-${level}-solid`))[i]!))
        expect(d, `${tone} is near --sev-${level}-solid`).toBeGreaterThanOrEqual(60)
      }
    }
  })
})
