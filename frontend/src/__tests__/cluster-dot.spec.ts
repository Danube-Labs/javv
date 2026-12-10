/**
 * The state dot of the selected cluster (issue 1347, comment 7544843033): gray after the
 * retirement, amber while it retires soon or is past its date, red when a scanner is silent past
 * the freshness window, green in the other cases, and gray while the freshness read is not back
 * or has failed.
 */
import { describe, expect, it } from 'vitest'

import { clusterDot } from '@/system/clusterDot'
import type { FreshnessCheck, FreshnessRow } from '@/system/freshness'
import type { RetirementStatus } from '@/system/retirement'

const DAY = 86_400
const THRESHOLD = 3 * DAY
const row = (silentFor: number): FreshnessRow => ({
  scanner: 'trivy',
  last_ingest_at: '2026-12-01T00:00:00Z',
  silent_for_seconds: silentFor,
})
const ok = (rows: FreshnessRow[]): FreshnessCheck => ({ kind: 'ok', rows, checkedAt: 0 })
const ACTIVE: RetirementStatus = { kind: 'active' }

describe('clusterDot', () => {
  it('is green when each scanner sent data inside the window', () => {
    expect(clusterDot(ACTIVE, ok([row(DAY), row(2 * DAY)]), THRESHOLD)).toBe('ok')
  })

  it('is red when one scanner is silent past the window', () => {
    expect(clusterDot(ACTIVE, ok([row(DAY), row(4 * DAY)]), THRESHOLD)).toBe('silent')
  })

  it('reads the rows that it kept after a later read failed, as the banner does', () => {
    expect(clusterDot(ACTIVE, { kind: 'outdated', rows: [row(4 * DAY)], checkedAt: 0 }, THRESHOLD)).toBe('silent')
  })

  it('is gray, not green, when a later read failed and the kept rows show no silent scanner', () => {
    expect(clusterDot(ACTIVE, { kind: 'outdated', rows: [row(DAY)], checkedAt: 0 }, THRESHOLD)).toBe('none')
  })

  it('is gray, never green, while the read is not back or after a failed read', () => {
    expect(clusterDot(ACTIVE, { kind: 'pending' }, THRESHOLD)).toBe('none')
    expect(clusterDot(ACTIVE, { kind: 'failed' }, THRESHOLD)).toBe('none')
  })

  it('is amber while the cluster retires soon or is past its date, whatever the scanners do', () => {
    expect(clusterDot({ kind: 'warning', days: 5, silentDays: 9 }, ok([row(9 * DAY)]), THRESHOLD)).toBe('retiring')
    expect(clusterDot({ kind: 'held', silentDays: 30 }, { kind: 'pending' }, THRESHOLD)).toBe('retiring')
  })

  it('is gray after the retirement', () => {
    expect(clusterDot({ kind: 'retired' }, ok([row(DAY)]), THRESHOLD)).toBe('none')
  })

  it('takes the window that it gets, not a fixed one', () => {
    expect(clusterDot(ACTIVE, ok([row(2 * DAY)]), DAY)).toBe('silent')
  })
})
