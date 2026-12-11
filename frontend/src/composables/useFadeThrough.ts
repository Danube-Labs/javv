/**
 * When a choice changes, the parts that show it fade through. Before, they changed in one frame
 * (operator rulings 2026-12-11 on the picker page, issue 1365: the scanner boxes of All clusters).
 * The parts fade out in --dur-quick. Then the shown value takes the new choice, and the
 * parts fade in and grow from 96% in --dur-panel, on --ease-out.
 *
 * Only opacity and transform move, so no layout animates (DESIGN.md §9). The parts are not made
 * again: what stays keeps its state, such as the number of a count (ruling Q1 B). Reduced motion, an
 * unknown motion preference or a browser with no animate() shows the new value at once.
 */
import { nextTick, onUnmounted, shallowRef, watch, type ShallowRef } from 'vue'

import { cssTimeMs, motionToken } from '@/composables/useStretchWidth'
import { logger } from '@/lib/logger'

export function useFadeThrough<T>(source: () => T, parts: () => HTMLElement[]): ShallowRef<T> {
  const shown = shallowRef(source()) as ShallowRef<T>
  /** the number of the newest change: an older change that ends later does not show its value */
  let run = 0

  watch(source, async (value) => {
    const mine = ++run
    const els = parts()
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? true
    if (reduced || els.length === 0 || els.some((el) => typeof el.animate !== 'function')) {
      // a fade out of an earlier change can still hold the parts at opacity 0, because its fill is
      // forwards. Reduced motion that comes on during a fade gives this case.
      for (const el of els) for (const a of el.getAnimations?.() ?? []) a.cancel()
      shown.value = value
      return
    }
    const easing = motionToken('--ease-out', 'cubic-bezier(0.16, 1, 0.3, 1)')
    const out = els.map((el) => {
      // from the opacity that it shows now, so a second change during a fade does not flash
      const from = getComputedStyle(el).opacity || '1'
      for (const a of el.getAnimations()) a.cancel()
      return el.animate([{ opacity: from }, { opacity: 0 }], {
        duration: cssTimeMs(motionToken('--dur-quick', '120ms')),
        easing,
        fill: 'forwards',
      }).finished
    })
    try {
      await Promise.all(out)
    } catch (e) {
      // a newer change cancels this fade out with an AbortError, and that change shows its own
      // value. Another error is not expected: the log keeps it, and the change goes on.
      if (!(e instanceof DOMException && e.name === 'AbortError')) logger.warn('fade_through_failed', { error: String(e) })
    }
    if (mine !== run) return
    shown.value = value
    await nextTick()
    if (mine !== run) return
    for (const el of parts()) {
      for (const a of el.getAnimations()) a.cancel()
      el.animate([{ opacity: 0, transform: 'scale(0.96)' }, { opacity: 1, transform: 'none' }], {
        duration: cssTimeMs(motionToken('--dur-panel', '200ms')),
        easing,
      })
    }
  })
  onUnmounted(() => {
    run++
  })
  return shown
}
