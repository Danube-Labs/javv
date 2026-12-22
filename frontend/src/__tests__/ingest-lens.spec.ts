import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { BarSeriesOption, EChartsOption } from 'echarts'

import { scannerFreshnessApiV1ScannersFreshnessGet, scansTrendApiV1TrendsScansGet } from '@/api/generated'
import {
  bucketEndT,
  buildIngestLensOption,
  ingestInterval,
  imagesAsLensSeries,
  ingestLensDates,
  onAxis,
  type ScansTrend,
  type ScansTrendPoint,
} from '@/charts/buildIngestLensOption'
import type { ScanActivityData } from '@/charts/buildScanActivityOption'
import type { TooltipParam } from '@/charts/chartTooltip'
import EChart from '@/components/charts/EChart.vue'
import IngestLens from '@/components/dashboards/IngestLens.vue'
import { useTimeTravelStore } from '@/stores/timeTravel'
import { CHART_SCANNER } from '@/styles/tokens'

import { okWithoutBody } from './helpers/okWithoutBody'

vi.mock('@/api/generated', async (importOriginal) =>
  (await import('./helpers/mockSdk')).mockSdk(importOriginal, {
    scansTrendApiV1TrendsScansGet: vi.fn<() => Promise<unknown>>(),
    scannerFreshnessApiV1ScannersFreshnessGet: vi.fn<() => Promise<unknown>>(),
  }),
)

const pts = (scans: number[]) =>
  scans.map((n, i) => ({ date: `2026-07-0${i + 1}T00:00:00.000Z`, scans: n }))
/** A point of `GET /trends/scans`: one run of `images` images, so scans equal images. */
const apiPt = (date: string, images: number, runs = images ? 1 : 0): ScansTrendPoint => ({
  date,
  scans: images * runs,
  images,
  runs,
})
const apiPts = (images: number[]) => images.map((n, i) => apiPt(`2026-07-0${i + 1}T00:00:00.000Z`, n))
/** The value of a bar, plain or in a data item with the runs of its hover. */
const barValue = (d: unknown) => (typeof d === 'object' && d !== null ? (d as { value: number }).value : d)

describe('buildIngestLensOption (compact scan-activity variant)', () => {
  const data: ScanActivityData = { trivy: pts([2, 0, 1]), grype: pts([1, 1, 0]) }

  it('keeps one bar series per scanner — never merged — with the pinned colors', () => {
    const series = buildIngestLensOption(data).series as BarSeriesOption[]
    expect(series.map((s) => s.name)).toEqual(['trivy', 'grype'])
    expect(series[0]!.data).toEqual([2, 0, 1])
    expect((series[0]!.itemStyle as { color: string }).color).toBe(CHART_SCANNER.trivy)
    expect((series[1]!.itemStyle as { color: string }).color).toBe(CHART_SCANNER.grype)
  })

  it('squeezes the frame for the strip and pins whole-run y ticks', () => {
    const option = buildIngestLensOption(data)
    expect((option.grid as { top: number }).top).toBeLessThan(12)
    expect((option.yAxis as { minInterval: number }).minInterval).toBe(1)
  })

  it('empty series → no bars (the component renders the copy instead)', () => {
    expect((buildIngestLensOption({}).series as BarSeriesOption[]).length).toBe(0)
  })
})

describe('click-to-rewind mapping (D28: a day bucket → the whole-app T)', () => {
  it('dataIndex maps through the same date axis the bars use', () => {
    expect(ingestLensDates({ trivy: pts([2, 0, 1]) })).toEqual([
      '2026-07-01T00:00:00.000Z',
      '2026-07-02T00:00:00.000Z',
      '2026-07-03T00:00:00.000Z',
    ])
    // trivy absent → grype rows carry the axis
    expect(ingestLensDates({ grype: pts([1]) })).toEqual(['2026-07-01T00:00:00.000Z'])
  })

  it('a finished day rewinds to its END; a day still in progress is "now" (null)', () => {
    const nowMs = Date.parse('2026-07-10T12:00:00Z')
    expect(bucketEndT('2026-07-08T00:00:00.000Z', nowMs)).toBe('2026-07-08T23:59:59.999Z')
    expect(bucketEndT('2026-07-10T00:00:00.000Z', nowMs)).toBeNull()
  })

  it('hourly buckets rewind to the hour end (the 4-hour-cadence lens, audit 343)', () => {
    const nowMs = Date.parse('2026-07-10T12:30:00Z')
    expect(bucketEndT('2026-07-10T08:00:00.000Z', nowMs, 'hour')).toBe('2026-07-10T08:59:59.999Z')
    expect(bucketEndT('2026-07-10T12:00:00.000Z', nowMs, 'hour')).toBeNull()
  })
})

// issue 1292, D4 B: the strips of a band put each count at its date of one axis, up to now
describe('imagesAsLensSeries (pure, issue 1409): the bar is the images, the hover has the runs', () => {
  it('maps each point of the route to its images and runs, and keeps each scanner apart', () => {
    const series: ScansTrend = {
      trivy: [apiPt('2026-12-21T00:00:00.000Z', 27, 2)],
      grype: [apiPt('2026-12-21T00:00:00.000Z', 27, 1)],
    }
    expect(series.trivy![0]!.scans).toBe(54)
    expect(imagesAsLensSeries(series)).toEqual({
      trivy: [{ date: '2026-12-21T00:00:00.000Z', scans: 27, runs: 2 }],
      grype: [{ date: '2026-12-21T00:00:00.000Z', scans: 27, runs: 1 }],
    })
    expect(imagesAsLensSeries({})).toEqual({})
  })

  it('onAxis keeps the runs of a bucket, and a bucket with no scan has none', () => {
    const axis = ['2026-12-20T00:00:00.000Z', '2026-12-21T00:00:00.000Z']
    const out = onAxis(imagesAsLensSeries({ trivy: [apiPt(axis[1]!, 27, 2)] }), axis)
    expect(out.trivy).toEqual([
      { date: axis[0], scans: 0 },
      { date: axis[1], scans: 27, runs: 2 },
    ])
    // a day with no run draws a plain 0, so its hover has no "0 runs"
    const data = (buildIngestLensOption(out).series as BarSeriesOption[])[0]!.data
    expect(data).toEqual([0, { value: 27, tip: '2 runs' }])
  })
})

describe('onAxis (pure): each count at its date of the range axis', () => {
  const axis = ['2026-09-20T00:00:00.000Z', '2026-09-20T01:00:00.000Z', '2026-09-20T02:00:00.000Z']
  it('fills the hours after the last scan with zeros, and keeps one series per scanner', () => {
    const series: ScanActivityData = {
      trivy: [{ date: '2026-09-20T00:00:00.000Z', scans: 3 }],
      grype: [{ date: '2026-09-20T01:00:00.000Z', scans: 2 }],
    }
    expect(onAxis(series, axis)).toEqual({
      trivy: [
        { date: axis[0], scans: 3 },
        { date: axis[1], scans: 0 },
        { date: axis[2], scans: 0 },
      ],
      grype: [
        { date: axis[0], scans: 0 },
        { date: axis[1], scans: 2 },
        { date: axis[2], scans: 0 },
      ],
    })
  })
  it('a scanner with no points stays out, so the strip still shows its empty text', () => {
    expect(onAxis({ trivy: [] }, axis)).toEqual({})
  })
})

describe('ingestInterval (short live ranges bucket hourly)', () => {
  it('≤2 days at T=now → hour; longer or past T → day', () => {
    expect(ingestInterval(1, null)).toBe('hour')
    expect(ingestInterval(0.02, null)).toBe('hour')
    expect(ingestInterval(2, null)).toBe('hour')
    expect(ingestInterval(30, null)).toBe('day')
    expect(ingestInterval(1, '2026-07-08T00:00:00Z')).toBe('day') // the reader is daily-only
  })

  it('hourly option relabels the axis in HH:mm', () => {
    const series = { trivy: [{ date: '2026-07-10T08:00:00.000Z', scans: 2 }] }
    const opt = buildIngestLensOption(series, 'hour')
    expect((opt.xAxis as { data: string[] }).data.every((l) => /^\d{2}:\d{2}$/.test(l))).toBe(true)
  })
})

describe('IngestLens head (issue 341: the guide popover, plain copy)', () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:any(.*)*', component: { template: '<div />' } }],
  })
  const ok = <T,>(data: T) => ({ data, response: { ok: true, status: 200 } })

  async function mountLens(series: ScansTrend) {
    vi.mocked(scansTrendApiV1TrendsScansGet).mockResolvedValue(ok({ series }) as never)
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockResolvedValue(
      ok({
        scanners: [{ scanner: 'trivy', last_ingest_at: '2026-10-01T08:30:00Z', silent_for_seconds: 600 }],
      }) as never,
    )
    const w = mount(IngestLens, {
      props: { clusterId: 'c-1' },
      global: { plugins: [router], stubs: { EChart: true } },
    })
    await flushPromises()
    return w
  }

  beforeEach(() => setActivePinia(createPinia()))

  it('puts the guide popover beside the explanation, outside the part that truncates', async () => {
    const w = await mountLens({ trivy: apiPts([1]) })
    const help = w.find('.il-head > .il-help')
    expect(help.exists()).toBe(true)
    expect(w.find('.il-sub .il-help').exists()).toBe(false)
    await help.find('button').trigger('click')
    expect(help.find('a.gl-pop-link').attributes('href')).toBe('/guide#time-range')
  })

  it('a past sub-day range notes its daily bars without an em dash', async () => {
    const tt = useTimeTravelStore()
    tt.rewindTo('2026-09-30T12:00:00.000Z')
    tt.setWindow(0.25, 'Last 6 hours')
    const w = await mountLens({ trivy: apiPts([1]) })
    const sub = w.find('.il-sub').text()
    expect(sub).toContain('The chart has one bar for each day. It shows all of the last day')
    expect(sub).not.toContain('—')
  })

  it('a refused freshness read drops the old "last ingest" time for "-" (issue 833, F5)', async () => {
    const w = await mountLens({ trivy: apiPts([1]) })
    expect(w.find('.il-last').text()).toMatch(/^last scan trivy/)
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockResolvedValue({
      error: {},
      response: { ok: false, status: 503 },
    } as never)
    useTimeTravelStore().setWindow(7, 'Last 7 days')
    await flushPromises()
    expect(w.find('.il-last').text()).toBe('last scan -')
  })

  it('the bars run to the hour of now, as the New findings strip under them (issue 1292, D4 B)', async () => {
    vi.useFakeTimers({ now: new Date('2026-09-21T03:30:00Z'), toFake: ['Date'] })
    useTimeTravelStore().setWindow(1, 'Last 24 hours')
    // the backend ends its hourly series at the last scan, here 01:00
    const w = await mountLens({
      trivy: [apiPt('2026-09-20T03:00:00.000Z', 1), apiPt('2026-09-21T01:00:00.000Z', 2)],
    })
    const option = w.findComponent(EChart).props('option') as EChartsOption
    const data = ((option.series as BarSeriesOption[])[0]!.data as unknown[]).map(barValue)
    // the exact range (issue 1291): 20 Sep 03:30 to 21 Sep 03:30, in the hours 03:00 to 03:00
    expect(data).toHaveLength(25)
    expect(data[0]).toBe(1)
    expect(data[22]).toBe(2)
    expect(data.slice(23)).toEqual([0, 0])
    vi.useRealTimers()
  })

  it('Last 1 hour sends its length, and the axis has the hours of that hour only (issue 1291)', async () => {
    vi.useFakeTimers({ now: new Date('2026-11-20T10:31:00Z'), toFake: ['Date'] })
    useTimeTravelStore().setWindow(0.0417, 'Last 1 hour')
    const w = await mountLens({ trivy: [apiPt('2026-11-20T10:00:00.000Z', 3)] })
    expect(vi.mocked(scansTrendApiV1TrendsScansGet).mock.calls.at(-1)?.[0].query).toEqual({
      cluster_id: 'c-1',
      window_seconds: 3600,
      interval: 'hour',
    })
    const option = w.findComponent(EChart).props('option') as EChartsOption
    expect(((option.series as BarSeriesOption[])[0]!.data as unknown[]).map(barValue)).toEqual([0, 3]) // 09:00 and 10:00
    expect(w.find('.il-sub').text()).not.toContain('one bar for each day')
    vi.useRealTimers()
  })

  it('the hover names what a bar counts after the time of the bar (issue 1292)', async () => {
    const w = await mountLens({ trivy: apiPts([1]) })
    const option = w.findComponent(EChart).props('option') as EChartsOption
    const format = (option.tooltip as { formatter: (p: TooltipParam[]) => HTMLElement }).formatter
    const tip = format([{ axisValueLabel: '1 Jul', seriesName: 'trivy', value: 1 }])
    expect(tip.querySelector('.chart-tip-head')?.textContent).toBe('1 Jul · images scanned')
  })

  it('draws the images of a day, gives its runs in the hover and names the images in the head (issue 1409)', async () => {
    // alpha on 21 Dec: trivy ran two times over the same 27 images, grype one time
    vi.useFakeTimers({ now: new Date('2026-07-01T12:00:00Z'), toFake: ['Date'] })
    useTimeTravelStore().setWindow(30, 'Last 30 days')
    const w = await mountLens({
      trivy: [apiPt('2026-07-01T00:00:00.000Z', 27, 2)],
      grype: [apiPt('2026-07-01T00:00:00.000Z', 27, 1)],
    })
    expect(w.find('.il-sub').text()).toMatch(/^Images scanned each day · /)
    const option = w.findComponent(EChart).props('option') as EChartsOption
    const [trivy, grype] = option.series as BarSeriesOption[]
    // the last bar is today; the days before it had no scan
    expect(trivy!.data!.at(-1)).toEqual({ value: 27, tip: '2 runs' })
    expect(grype!.data!.at(-1)).toEqual({ value: 27, tip: '1 run' })
    expect(trivy!.data!.slice(0, -1).every((d) => d === 0)).toBe(true)
    const format = (option.tooltip as { formatter: (p: TooltipParam[]) => HTMLElement }).formatter
    const tip = format([
      { axisValueLabel: '1 Jul', seriesName: 'trivy', value: 27, data: trivy!.data!.at(-1) },
      { axisValueLabel: '1 Jul', seriesName: 'grype', value: 27, data: grype!.data!.at(-1) },
    ])
    expect([...tip.querySelectorAll('.chart-tip-val')].map((v) => v.textContent)).toEqual(['27 · 2 runs', '27 · 1 run'])
    vi.useRealTimers()
  })

  it('a quiet range at now says when the table was last updated, without an em dash', async () => {
    const w = await mountLens({})
    const empty = w.find('.il-empty').text()
    expect(empty).toMatch(/^No scans in this range\. The table shows the state of the last scan/)
    expect(empty).not.toContain('—')
  })
})

// issue 749: the Overview threw "reading 'series'" from this read during the e2e suite
describe('IngestLens read', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('an OK reply whose body could not be read is a failed read, not a throw', async () => {
    const thrown: string[] = []
    vi.mocked(scansTrendApiV1TrendsScansGet).mockResolvedValue(okWithoutBody())
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockResolvedValue(okWithoutBody())
    const w = mount(IngestLens, {
      props: { clusterId: 'c-1' },
      global: {
        plugins: [createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<div />' } }] })],
        stubs: { EChart: true },
        config: { errorHandler: (err) => void thrown.push((err as Error).message) },
      },
    })
    await flushPromises()
    expect(thrown).toEqual([])
    expect(w.find('.il-empty').text()).toBe('JAVV cannot show the scans. Check the backend connection.')
  })
})

describe('IngestLens filters (issue 1293): the filters a scan record holds', () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:any(.*)*', component: { template: '<div />' } }] })
  const ok = <T,>(data: T) => ({ data, response: { ok: true, status: 200 } })
  const series = { trivy: pts([2, 3]) }

  function mountLens(filters?: Record<string, unknown>) {
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockResolvedValue(ok({ scanners: [] }) as never)
    return mount(IngestLens, {
      props: { clusterId: 'c-1', ...(filters ? { filters } : {}) },
      global: { plugins: [router], stubs: { EChart: true } },
    })
  }
  const sent = () => vi.mocked(scansTrendApiV1TrendsScansGet).mock.calls.map((c) => (c[0] as { query: Record<string, unknown> }).query)

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.mocked(scansTrendApiV1TrendsScansGet).mockReset()
    vi.mocked(scansTrendApiV1TrendsScansGet).mockResolvedValue(ok({ series }) as never)
  })

  it('sends the scan filters of the screen with its own range, and never the other filters', async () => {
    const w = mountLens({ cluster_id: 'c-1', window_days: 7, namespace: ['javv'], exclude_tag: ['dev'], severity: ['high'] })
    await flushPromises()
    expect(sent()).toEqual([{ cluster_id: 'c-1', days: 30, interval: 'day', namespace: ['javv'], exclude_tag: ['dev'] }])
    w.unmount()
  })

  it('with no filters it sends what it sent before', async () => {
    mountLens()
    await flushPromises()
    expect(sent()).toEqual([{ cluster_id: 'c-1', days: 30, interval: 'day' }])
  })

  it('says that the other filters do not apply, only while one is on', async () => {
    const w = mountLens({ cluster_id: 'c-1', namespace: ['javv'] })
    await flushPromises()
    expect(w.find('.il-sub').text()).not.toContain('filters apply')
    await w.setProps({ filters: { cluster_id: 'c-1', namespace: ['javv'], state: ['open'] } })
    await flushPromises()
    expect(w.find('.il-sub').text()).toContain('Only the namespace, image, tag, digest and scanner filters apply.')
  })

  it('while a scan filter applies, it shows no last scan: that time is the time of the whole cluster', async () => {
    vi.mocked(scansTrendApiV1TrendsScansGet).mockResolvedValue(ok({ series: {} }) as never)
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockResolvedValue(
      ok({ scanners: [{ scanner: 'trivy', last_ingest_at: '2026-10-01T08:30:00Z', silent_for_seconds: 600 }] }) as never,
    )
    const mountWith = (filters: Record<string, unknown>) =>
      mount(IngestLens, { props: { clusterId: 'c-1', filters }, global: { plugins: [router], stubs: { EChart: true } } })
    const filtered = mountWith({ cluster_id: 'c-1', namespace: ['shop'] })
    await flushPromises()
    expect(filtered.find('.il-last').exists()).toBe(false)
    expect(filtered.find('.il-empty').text()).toBe('No scans in this range.')
    // another filter alone changes no scan, so the time of the cluster is still true
    const other = mountWith({ cluster_id: 'c-1', severity: ['high'] })
    await flushPromises()
    expect(other.find('.il-last').text()).toContain('last scan trivy')
    expect(other.find('.il-empty').text()).toMatch(/^No scans in this range\. The table shows the state of the last scan/)
  })

  it('a 422 on the filters says so, and blames no connection (a value past the cap, or Tag with No tag)', async () => {
    vi.mocked(scansTrendApiV1TrendsScansGet).mockResolvedValue({ error: {}, response: { ok: false, status: 422 } } as never)
    const w = mountLens({ cluster_id: 'c-1', tag: ['1.4'], untagged: true })
    await flushPromises()
    expect(w.find('.il-empty').text()).toBe('JAVV cannot count the scans with these filters.')
    vi.mocked(scansTrendApiV1TrendsScansGet).mockResolvedValue({ error: {}, response: { ok: false, status: 500 } } as never)
    await w.setProps({ filters: { cluster_id: 'c-1', tag: ['1.5'] } })
    await flushPromises()
    expect(w.find('.il-empty').text()).toBe('JAVV cannot show the scans. Check the backend connection.')
  })

  it('reads the last scan only while no scan filter applies: under one it is not shown', async () => {
    const fresh = vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet)
    const w = mountLens({ cluster_id: 'c-1', severity: ['high'] })
    await flushPromises()
    expect(fresh).toHaveBeenCalledTimes(1)
    fresh.mockClear()
    await w.setProps({ filters: { cluster_id: 'c-1', namespace: ['shop'] } })
    await w.setProps({ filters: { cluster_id: 'c-1', namespace: ['data'] } })
    await flushPromises()
    expect(fresh).not.toHaveBeenCalled()
  })

  it('a refused last-scan read shows "-" until a scan filter applies, then no line at once', async () => {
    vi.mocked(scannerFreshnessApiV1ScannersFreshnessGet).mockResolvedValue({ error: {}, response: { ok: false, status: 503 } } as never)
    const w = mount(IngestLens, {
      props: { clusterId: 'c-1', filters: {} },
      global: { plugins: [router], stubs: { EChart: true } },
    })
    await flushPromises()
    expect(w.find('.il-last').text()).toBe('last scan -')
    vi.mocked(scansTrendApiV1TrendsScansGet).mockImplementation(() => new Promise(() => {}) as never)
    await w.setProps({ filters: { namespace: ['shop'] } })
    // the reply has not landed: the line goes with the filter, not with the next read
    expect(w.find('.il-last').exists()).toBe(false)
  })

  it('reads again when a scan filter changes, and not for an equal object or another filter', async () => {
    const w = mountLens({ cluster_id: 'c-1', namespace: ['javv'] })
    await flushPromises()
    await w.setProps({ filters: { cluster_id: 'c-1', namespace: ['javv'] } })
    await w.setProps({ filters: { cluster_id: 'c-1', namespace: ['javv'], severity: ['low'] } })
    await flushPromises()
    expect(sent()).toHaveLength(1)
    await w.setProps({ filters: { cluster_id: 'c-1', namespace: ['shop'] } })
    await flushPromises()
    expect(sent().map((q) => q.namespace)).toEqual([['javv'], ['shop']])
  })

  it('an older reply that lands after a newer one does not take the strip', async () => {
    let first!: (v: unknown) => void
    vi.mocked(scansTrendApiV1TrendsScansGet)
      .mockImplementationOnce(() => new Promise((r) => (first = r)) as never)
      .mockResolvedValueOnce(ok({ series: { grype: pts([5]) } }) as never)
    const w = mountLens({ namespace: ['javv'] })
    await flushPromises()
    await w.setProps({ filters: { namespace: ['shop'] } })
    await flushPromises()
    first(ok({ series: { trivy: pts([9, 9]) } }))
    await flushPromises()
    const option = w.findComponent(EChart).props('option') as EChartsOption
    const names = (option.series as BarSeriesOption[]).map((s) => s.name)
    expect(names).toEqual(['grype'])
  })
})
