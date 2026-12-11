/**
 * useFadeThrough (operator ruling 2026-12-11, issue 1365, the scanner boxes of All clusters): on a
 * new choice the parts fade out in --dur-quick, the shown value takes the choice, and the parts fade
 * in and grow from 96% in --dur-panel, on --ease-out. Transform and opacity only. Reduced motion,
 * an unknown motion preference or a browser with no animate() shows the new value at once. jsdom has
 * no Web Animations, so each part gets an animate() of this spec that the test ends by hand.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'

import { useFadeThrough } from '@/composables/useFadeThrough'

interface Call {
  el: HTMLElement
  keyframes: Keyframe[]
  options: KeyframeAnimationOptions
  end: () => void
  cancel: () => void
}
let calls: Call[] = []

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

/** a host with two parts; `shown` is what the parts show */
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
    el.animate = ((keyframes: Keyframe[], options: KeyframeAnimationOptions) => {
      let end!: () => void
      const finished = new Promise<void>((res) => (end = res))
      const call: Call = { el, keyframes, options, end, cancel: vi.fn<() => void>() }
      calls.push(call)
      return { finished, cancel: call.cancel } as unknown as Animation
    }) as HTMLElement['animate']
    el.getAnimations = () => []
  }
  return { w, choice, shown: () => shown.value }
}

beforeEach(() => {
  calls = []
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
