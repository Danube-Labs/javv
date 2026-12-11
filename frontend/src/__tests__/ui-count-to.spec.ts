/**
 * UiCountTo (issue 1347, operator rulings of 2026-12-10): a number of a numbers strip counts to its
 * new value in --dur-count (700 ms) with a soft start, from the value that it shows. Reduced motion
 * shows the new value at once, and a screen reader reads the final value only. The frames run on a
 * clock of this spec, so each step is exact.
 */
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

import UiCountTo from '@/components/ui/UiCountTo.vue'

let clock = 0
let nextId = 0
const frames = new Map<number, FrameRequestCallback>()
/** runs the frames that wait, at the time `ms` */
function tick(ms: number) {
  clock = ms
  const due = [...frames.values()]
  frames.clear()
  due.forEach((cb) => cb(clock))
}
function motionPreference(reduce: boolean | null) {
  if (reduce === null) {
    Reflect.deleteProperty(window, 'matchMedia')
    return
  }
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: (q: string) => ({ matches: reduce && q.includes('reduce'), media: q }),
  })
}
/** the digits that a person sees, and the text that a screen reader reads */
const seen = (w: ReturnType<typeof mount>) => {
  const moving = w.find('[aria-hidden="true"]')
  return moving.exists() ? moving.text() : w.text()
}
/** the text outside each aria-hidden part: what a screen reader reads */
const heard = (w: ReturnType<typeof mount>) => {
  const copy = w.element.cloneNode(true) as HTMLElement
  copy.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove())
  return (copy.textContent ?? '').trim()
}

beforeEach(() => {
  clock = 0
  frames.clear()
  vi.spyOn(performance, 'now').mockImplementation(() => clock)
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
    frames.set(++nextId, cb)
    return nextId
  })
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation((id) => void frames.delete(id))
  motionPreference(false)
})
afterEach(() => {
  vi.restoreAllMocks()
  motionPreference(null)
  document.documentElement.style.removeProperty('--dur-count')
})

describe('UiCountTo', () => {
  it('counts up from zero when it first shows, with a soft start, and ends on the plain number', async () => {
    const w = mount(UiCountTo, { props: { value: 1000 } })
    await nextTick()
    expect(seen(w)).toBe('0')
    tick(350) // half of 700 ms: the soft start is at 87.5 % of the way
    await nextTick()
    expect(seen(w)).toBe('875')
    tick(700)
    await nextTick()
    expect(w.find('[aria-hidden="true"]').exists()).toBe(false)
    expect(w.text()).toBe('1,000')
    expect(frames.size).toBe(0)
  })

  it('a new value counts from the value that it shows, not from zero', async () => {
    const w = mount(UiCountTo, { props: { value: 1000 } })
    tick(350)
    await nextTick()
    expect(seen(w)).toBe('875')
    await w.setProps({ value: 2000 })
    tick(350) // the new count starts at this time
    await nextTick()
    expect(seen(w)).toBe('875')
    tick(1050)
    await nextTick()
    expect(w.text()).toBe('2,000')
  })

  it('a frame with a time before the start of the count shows the start value, never a negative number', async () => {
    // the browser gives a frame the time at which the frame began, which can come before the
    // performance.now() of the start: on All clusters a count from 0 showed -62 for one frame
    clock = 100
    const w = mount(UiCountTo, { props: { value: 1000 } })
    tick(84)
    await nextTick()
    expect(seen(w)).toBe('0')
  })

  it('a count down with a frame time before its start never goes above the start value', async () => {
    const w = mount(UiCountTo, { props: { value: 1000 } })
    tick(700)
    await nextTick()
    expect(w.text()).toBe('1,000')
    clock = 2000
    await w.setProps({ value: 0 })
    tick(1990) // a frame that began 10 ms before the start of the count down
    await nextTick()
    expect(seen(w)).toBe('1,000') // not 1,043
  })

  it('a screen reader reads the final value only, while the digits move', async () => {
    const w = mount(UiCountTo, { props: { value: 1800, suffix: '%' } })
    tick(100)
    await nextTick()
    expect(seen(w)).not.toBe('1,800%')
    expect(heard(w)).toBe('1,800%')
  })

  it('a count that leaves the page mid-way stops its frames', async () => {
    const w = mount(UiCountTo, { props: { value: 1000 } })
    tick(100)
    await nextTick()
    expect(frames.size).toBe(1)
    w.unmount()
    expect(frames.size).toBe(0)
  })

  it('reduced motion shows the new value at once, with no frame', async () => {
    motionPreference(true)
    const w = mount(UiCountTo, { props: { value: 1163 } })
    await w.setProps({ value: 907 })
    expect(w.text()).toBe('907')
    expect(w.find('[aria-hidden="true"]').exists()).toBe(false)
    expect(frames.size).toBe(0)
  })

  it('a browser that cannot tell the motion preference shows the value at once', async () => {
    motionPreference(null)
    const w = mount(UiCountTo, { props: { value: 42 } })
    await nextTick()
    expect(w.text()).toBe('42')
    expect(frames.size).toBe(0)
  })

  it('reads --dur-count in the two forms of the token: 700ms in dev, .7s after the minifier', async () => {
    for (const token of ['1400ms', '1.4s']) {
      document.documentElement.style.setProperty('--dur-count', token)
      frames.clear()
      clock = 0
      const w = mount(UiCountTo, { props: { value: 1000 } })
      tick(700) // half of 1,400 ms
      await nextTick()
      expect(seen(w)).toBe('875')
      w.unmount()
    }
  })
})
