/**
 * THE copy button (issue 1409, problem 5): it copies its text, says "Copied ✓", says "Copy" again
 * for a new text, and a blocked clipboard gets the toast of `copyText` with no "Copied ✓".
 */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/logger', () => ({
  logger: { debug: vi.fn<() => void>(), info: vi.fn<() => void>(), warn: vi.fn<() => void>(), error: vi.fn<() => void>() },
}))

import UiCopyButton from '@/components/ui/UiCopyButton.vue'
import { logger } from '@/lib/logger'
import { useToastStore } from '@/stores/toast'

const writeText = vi.fn<(text: string) => Promise<void>>()
const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard')

beforeEach(() => {
  setActivePinia(createPinia())
  writeText.mockReset()
  vi.mocked(logger.warn).mockReset()
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
})
afterEach(() => {
  if (original) Object.defineProperty(navigator, 'clipboard', original)
  else Reflect.deleteProperty(navigator, 'clipboard')
})

describe('UiCopyButton', () => {
  it('copies its whole text and says "Copied ✓"', async () => {
    writeText.mockResolvedValue()
    const w = mount(UiCopyButton, { props: { text: '{\n  "took": 3\n}', label: 'Copy the response' } })
    expect(w.get('button').text()).toBe('Copy')
    expect(w.get('button').attributes('aria-label')).toBe('Copy the response')
    await w.get('button').trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('{\n  "took": 3\n}')
    expect(w.get('button').text()).toBe('Copied ✓')
    expect(useToastStore().toasts).toEqual([])
  })

  it('tells a screen reader about the copy: the name of the button is its text, and a status line says it', async () => {
    writeText.mockResolvedValue()
    const w = mount(UiCopyButton, { props: { text: 'one', label: 'Copy the response' } })
    const status = () => w.get('[role="status"]')
    expect(status().text()).toBe('')
    await w.get('button').trigger('click')
    await flushPromises()
    expect(w.get('button').attributes('aria-label')).toBeUndefined()
    expect(w.get('button').text()).toBe('Copied ✓')
    expect(status().text()).toBe('Copied')
    await w.setProps({ text: 'two' })
    expect(w.get('button').attributes('aria-label')).toBe('Copy the response')
    expect(status().text()).toBe('')
  })

  it('says nothing to a screen reader when the browser blocks the copy: the toast tells it', async () => {
    writeText.mockRejectedValue(new DOMException('denied', 'NotAllowedError'))
    const w = mount(UiCopyButton, { props: { text: 'one', label: 'Copy the response' } })
    await w.get('button').trigger('click')
    await flushPromises()
    expect(w.get('button').attributes('aria-label')).toBe('Copy the response')
    expect(w.get('[role="status"]').text()).toBe('')
  })

  it('says "Copy" again when its text changes', async () => {
    writeText.mockResolvedValue()
    const w = mount(UiCopyButton, { props: { text: 'one' } })
    await w.get('button').trigger('click')
    await flushPromises()
    expect(w.get('button').text()).toBe('Copied ✓')
    await w.setProps({ text: 'two' })
    expect(w.get('button').text()).toBe('Copy')
  })

  it('a copy that ends after its text changed does not say "Copied ✓"', async () => {
    let end = () => {}
    writeText.mockReturnValue(new Promise<void>((resolve) => { end = resolve }))
    const w = mount(UiCopyButton, { props: { text: 'one' } })
    await w.get('button').trigger('click')
    await w.setProps({ text: 'two' })
    end()
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('one')
    expect(w.get('button').text()).toBe('Copy')
  })

  it('a blocked clipboard gets the toast and the log line, and no "Copied ✓"', async () => {
    writeText.mockRejectedValue(new DOMException('denied', 'NotAllowedError'))
    const w = mount(UiCopyButton, { props: { text: 'one' } })
    await w.get('button').trigger('click')
    await flushPromises()
    expect(w.get('button').text()).toBe('Copy')
    expect(useToastStore().toasts.map((t) => [t.kind, t.message])).toEqual([
      ['error', 'The browser blocked the clipboard, so JAVV did not copy the text. Select the text, then copy it.'],
    ])
    expect(logger.warn).toHaveBeenCalledWith('clipboard_blocked', { reason: 'NotAllowedError' })
  })

  it('a page with no clipboard (plain http) gets the same toast', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true })
    const w = mount(UiCopyButton, { props: { text: 'one' } })
    await w.get('button').trigger('click')
    await flushPromises()
    expect(w.get('button').text()).toBe('Copy')
    expect(useToastStore().toasts.map((t) => t.kind)).toEqual(['error'])
    expect(logger.warn).toHaveBeenCalledWith('clipboard_blocked', { reason: 'NotSupportedError' })
  })

  it('says a second copy of the same text again', async () => {
    writeText.mockResolvedValueOnce()
    const w = mount(UiCopyButton, { props: { text: 'one' } })
    await w.get('button').trigger('click')
    await flushPromises()
    expect(w.get('[role="status"]').text()).toBe('Copied')
    let end = () => {}
    writeText.mockReturnValueOnce(new Promise<void>((resolve) => { end = resolve }))
    await w.get('button').trigger('click')
    expect(w.get('[role="status"]').text()).toBe('')
    end()
    await flushPromises()
    expect(w.get('[role="status"]').text()).toBe('Copied')
  })

  it('gives the attributes of the screen to the button', () => {
    const w = mount(UiCopyButton, { props: { text: 'one' }, attrs: { class: 'mine', title: 'Copy it' } })
    expect(w.get('button').classes()).toContain('mine')
    expect(w.get('button').attributes('title')).toBe('Copy it')
  })

  it('passes its variant to the button', () => {
    const w = mount(UiCopyButton, { props: { text: 'one', variant: 'control' } })
    expect(w.get('button').classes()).toContain('ui-btn--control')
  })
})
