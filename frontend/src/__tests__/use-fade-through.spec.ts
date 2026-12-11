/**
 * useFadeThrough (operator ruling 2026-12-11, issue 1365, the scanner boxes of All clusters). On a
 * new choice, the parts fade out in --dur-quick. Then the shown value takes the choice, and the
 * parts fade in and grow from 96% in --dur-panel, on --ease-out. Only transform and opacity move.
 * Reduced motion, an unknown motion preference or a browser with no animate() shows the new value
 * at once.
 *
 * jsdom has no Web Animations, so each part gets an animate() of this spec. It acts as a browser
 * does. An animation with `fill: 'forwards'` stays on its part after it ends, and it holds its last
 * frame until a cancel. A cancel rejects its `finished`. The test ends each animation by hand.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'

import { useFadeThrough } from '@/composables/useFadeThrough'
import { logger } from '@/lib/logger'

vi.mock('@/lib/logger', () => ({
  logger: {
    debug: vi.fn<() => void>(),
    info: vi.fn<() => void>(),
    warn: vi.fn<() => void>(),
    error: vi.fn<() => void>(),
  },
}))

interface Call {
  el: HTMLElement
  keyframes: Keyframe[]
  options: KeyframeAnimationOptions
  end: () => void
  /** ends the animation with an error that is not a cancel */
  fail: (e: Error) => void
  cancel: ReturnType<typeof vi.fn<() => void>>
}
let calls: Call[] = []
/** the animations that each part holds now, as getAnimations() gives them */
const held = new Map<HTMLElement, Call[]>()
/** the opacity that a part shows: the last frame of a fade out that it still holds, else 1 */
const opacityOf = (el: HTMLElement) => {
  const hold = (held.get(el) ?? []).filter((c) => c.options.fill === 'forwards')
  return hold.length ? Number(hold.at(-1)!.keyframes.at(-1)!.opacity) : 1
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

/** a host with two parts. `shown` is what the parts show. */
function host() {
  const choice = ref('all')
  const parts = ref<HTMLElement[]>([])
  let shown!: ReturnType<typeof useFadeThrough<string>>
  const Comp = defineComponent({
    setup() {
      shown = useFadeThrough(() => choice.value, () => parts.value)
      return () => h('div', [h('p', { class: 'a' }, shown.value), h('p', { class: 'b' }, shown.value)])
    },
  })
  const w = mount(Comp)
  parts.value = [w.get('.a').element as HTMLElement, w.get('.b').element as HTMLElement]
  for (const el of parts.value) {
    held.set(el, [])
    el.animate = ((keyframes: Keyframe[], options: KeyframeAnimationOptions) => {
      let end!: () => void
      let fail!: (e: Error) => void
      const finished = new Promise<void>((res, rej) => {
        end = res
        fail = rej
      })
      const drop = () => held.set(el, held.get(el)!.filter((c) => c !== call))
      const call: Call = {
        el,
        keyframes,
        options,
        // an animation with no fill leaves its part when it ends. A forwards fill stays.
        end: () => {
          if (options.fill !== 'forwards') drop()
          end()
        },
        fail: (e: Error) => {
          drop()
          fail(e)
        },
        cancel: vi.fn<() => void>(() => {
          drop()
          fail(new DOMException('cancelled', 'AbortError'))
        }),
      }
      calls.push(call)
      held.get(el)!.push(call)
      return { finished, cancel: call.cancel } as unknown as Animation
    }) as HTMLElement['animate']
    el.getAnimations = () => held.get(el)!.map((c) => ({ cancel: c.cancel }) as unknown as Animation)
  }
  return { w, choice, parts: () => parts.value, shown: () => shown.value }
}

beforeEach(() => {
  calls = []
  held.clear()
  vi.mocked(logger.warn).mockReset()
  motionPreference(false)
})
afterEach(() => {
  motionPreference(null)
  document.documentElement.style.removeProperty('--dur-quick')
  document.documentElement.style.removeProperty('--dur-panel')
})

describe('useFadeThrough', () => {
  it('fades the parts out, then shows the new choice, then fades them in and grows them from 96%', async () => {
    const { choice, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    // the fade out runs on each part, and the parts still show the old choice
    expect(calls.map((c) => c.keyframes.at(-1))).toEqual([{ opacity: 0 }, { opacity: 0 }])
    expect(calls[0]!.options).toMatchObject({ duration: 120, fill: 'forwards' })
    expect(shown()).toBe('all')
    calls.forEach((c) => c.end())
    await flushPromises()
    expect(shown()).toBe('trivy')
    const fadeIn = calls.slice(2)
    expect(fadeIn).toHaveLength(2)
    expect(fadeIn[0]!.keyframes).toEqual([{ opacity: 0, transform: 'scale(0.96)' }, { opacity: 1, transform: 'none' }])
    expect(fadeIn[0]!.options.duration).toBe(200)
  })

  it('takes its times and its curve from the motion tokens, in the two forms of a time', async () => {
    document.documentElement.style.setProperty('--dur-quick', '.24s')
    document.documentElement.style.setProperty('--dur-panel', '400ms')
    const { choice } = host()
    choice.value = 'grype'
    await nextTick()
    expect(calls[0]!.options.duration).toBe(240)
    expect(calls[0]!.options.easing).toBe('cubic-bezier(0.16, 1, 0.3, 1)')
    calls.forEach((c) => c.end())
    await flushPromises()
    expect(calls.at(-1)!.options.duration).toBe(400)
  })

  it('a second choice during the fade out wins, and the first one never shows', async () => {
    const { choice, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    const first = calls.slice()
    choice.value = 'grype'
    await nextTick()
    first.forEach((c) => c.end())
    await flushPromises()
    expect(shown()).toBe('all')
    calls.slice(2).forEach((c) => c.end())
    await flushPromises()
    expect(shown()).toBe('grype')
  })

  it('the fade in first ends the fade out that still holds each part at opacity 0', async () => {
    const { choice, parts } = host()
    choice.value = 'trivy'
    await nextTick()
    calls.forEach((c) => c.end())
    await flushPromises()
    // without the cancel, the held fade out keeps the parts at 0 over the fade in
    expect(calls.slice(0, 2).every((c) => c.cancel.mock.calls.length === 1)).toBe(true)
    calls.slice(2).forEach((c) => c.end())
    expect(parts().map(opacityOf)).toEqual([1, 1])
  })

  it('a second choice cancels the fade out that runs, and the cancelled run ends quietly', async () => {
    const { choice, parts, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    const first = calls.slice()
    choice.value = 'grype'
    await nextTick()
    // the second fade out ended the first one, which rejected its finished: no error leaves the run
    expect(first.every((c) => c.cancel.mock.calls.length === 1)).toBe(true)
    calls.slice(2).forEach((c) => c.end())
    await flushPromises()
    expect(shown()).toBe('grype')
    calls.slice(4).forEach((c) => c.end())
    expect(parts().map(opacityOf)).toEqual([1, 1])
  })

  it('a fade out starts from the opacity that the part shows now', async () => {
    const { choice, parts } = host()
    parts()[0]!.style.opacity = '0.4'
    choice.value = 'trivy'
    await nextTick()
    expect(calls[0]!.keyframes[0]).toEqual({ opacity: '0.4' })
    expect(calls[1]!.keyframes[0]).toEqual({ opacity: '1' })
  })

  it('reduced motion that comes during a fade ends the held fade out, so the parts do not stay at 0', async () => {
    const { choice, parts, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    calls.forEach((c) => c.end()) // the fade out ends and holds each part at opacity 0
    motionPreference(true)
    choice.value = 'grype'
    await flushPromises()
    expect(shown()).toBe('grype')
    expect(parts().map(opacityOf)).toEqual([1, 1])
  })

  it('a cancel writes no log line, and another error of a fade out writes a warning and goes on', async () => {
    const { choice, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    choice.value = 'grype' // cancels the first fade out: an AbortError, which is normal
    await nextTick()
    await flushPromises()
    expect(logger.warn).not.toHaveBeenCalled()
    calls[2]!.fail(new Error('boom'))
    calls[3]!.end()
    await flushPromises()
    expect(logger.warn).toHaveBeenCalledWith('fade_through_failed', { error: 'Error: boom' })
    expect(shown()).toBe('grype')
  })

  it('reduced motion shows the new choice at once, with no animation', async () => {
    motionPreference(true)
    const { choice, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    expect(shown()).toBe('trivy')
    expect(calls).toHaveLength(0)
  })

  it('a browser that cannot tell the motion preference shows the new choice at once', async () => {
    motionPreference(null)
    const { choice, shown } = host()
    choice.value = 'trivy'
    await nextTick()
    expect(shown()).toBe('trivy')
    expect(calls).toHaveLength(0)
  })
})
