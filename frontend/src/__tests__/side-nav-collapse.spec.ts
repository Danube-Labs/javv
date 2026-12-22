/**
 * The head of the sidebar, option C (operator ruling 2026-12-10, issue 1347): the collapse button
 * is the first item of the head in both states, so it keeps the top-left corner on the axis of the
 * menu icons. The brand comes and goes with the in-flow fade `t-fade`. The head is 57px with its
 * line, as the top bar, and the collapsed sidebar draws no divider of its own under it.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { parse as parseSfc } from 'vue/compiler-sfc'

import SideNav from '@/components/chrome/SideNav.vue'
import { useAuthStore } from '@/stores/auth'

vi.mock('@/api/generated', async (importOriginal) =>
  (await import('./helpers/mockSdk')).mockSdk(importOriginal, {
    getMetaApiV1MetaGet: vi.fn<() => Promise<unknown>>().mockResolvedValue({
      data: { version: '0.9.16', mapping_version: 20, envelope_versions: [5] },
      response: { ok: true, status: 200 },
    }),
  }),
)

const router = createRouter({
  history: createMemoryHistory(),
  routes: [{ path: '/:any(.*)*', component: { template: '<div />' } }],
})

const css = parseSfc(readFileSync(join(__dirname, '../components/chrome/SideNav.vue'), 'utf8'))
  .descriptor.styles.map((s) => s.content)
  .join('\n')
const rule = (selector: string): string => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(`(?:^|\\n)${esc} \\{([^}]*)\\}`).exec(css)?.[1] ?? ''
}

async function mountNav(collapsed: boolean) {
  localStorage.setItem('javv.sidebar.collapsed', collapsed ? '1' : '0')
  // every group of the nav, so the collapsed sidebar has groups after the first
  useAuthStore().user = { username: 'admin', role: 'admin', capabilities: ['*'], must_change: false }
  const w = mount(SideNav, { global: { plugins: [router] } })
  await flushPromises()
  return w
}

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
})

describe('the head of the sidebar', () => {
  it.each([
    ['open', false],
    ['collapsed', true],
  ])('%s: the collapse button is the first item of the head', async (_state, collapsed) => {
    const w = await mountNav(collapsed)
    const first = w.find('.side-top').element.firstElementChild
    expect(first?.classList.contains('side-collapse')).toBe(true)
    expect(w.find('.side-collapse').attributes('aria-expanded')).toBe(String(!collapsed))
  })

  it('shows the brand when open, and no brand when collapsed', async () => {
    expect((await mountNav(false)).find('.side-top .side-brand').exists()).toBe(true)
    expect((await mountNav(true)).find('.side-top .side-brand').exists()).toBe(false)
  })

  it('a click toggles the state, aria-expanded and the stored choice', async () => {
    const w = await mountNav(false)
    await w.find('.side-collapse').trigger('click')
    expect(w.find('.side-collapse').attributes('aria-expanded')).toBe('false')
    expect(localStorage.getItem('javv.sidebar.collapsed')).toBe('1')
    await w.find('.side-collapse').trigger('click')
    expect(w.find('.side-collapse').attributes('aria-expanded')).toBe('true')
    expect(localStorage.getItem('javv.sidebar.collapsed')).toBe('0')
  })

  it('the brand comes and goes with the in-flow fade t-fade', () => {
    const tpl = parseSfc(readFileSync(join(__dirname, '../components/chrome/SideNav.vue'), 'utf8')).descriptor.template!.content
    expect(tpl).toMatch(/<Transition name="t-fade">\s*<RouterLink v-if="!collapsed"[^>]*class="side-brand press"/)
  })

  it('the collapsed sidebar draws no divider under the head, only between the groups after it', async () => {
    const w = await mountNav(true)
    const groups = w.findAll('.side-group')
    expect(groups.length).toBeGreaterThan(1)
    expect(groups[0]!.find('.side-sep').exists()).toBe(false)
    for (const g of groups.slice(1)) expect(g.find('.side-sep').exists()).toBe(true)
  })

  it('open, the foot sits on the axis: the health dot centered at x = 32, the versions at x = 46', () => {
    // the foot starts at x = 14; the dot is 8px wide and the gap to the health text is 10px
    expect(rule('.sidebar:not(.collapsed) .sweep')).toContain('padding-left: 14px;')
    expect(rule('.sweep')).toContain('gap: 10px;')
    expect(rule('.sweep-dot')).toContain('width: 8px;')
    expect(rule('.sidebar:not(.collapsed) .side-version')).toContain('padding-left: 32px;')
  })

  it('the head is 57px with its line; the button sits at x = 18 in both states (center x = 32)', () => {
    expect(rule('.side-top')).toContain('height: 57px;')
    expect(rule('.side-top')).toContain('border-bottom: 1px solid var(--side-foot-line);')
    // open: sidebar padding 14 - head margin 14 + head padding 14 + button margin 4 = 18
    expect(rule('.sidebar')).toContain('padding: 0 14px 16px;')
    expect(rule('.side-top')).toContain('margin: 0 -14px 16px;')
    expect(rule('.side-top')).toContain('padding: 0 14px;')
    expect(rule('.side-collapse')).toContain('margin-left: 4px;')
    // collapsed: 10 - 10 + 10 + 8 = 18
    expect(rule('.sidebar.collapsed')).toContain('padding: 0 10px 16px;')
    expect(rule('.collapsed .side-top')).toContain('margin: 0 -10px 16px;')
    expect(rule('.collapsed .side-top')).toContain('padding: 0 10px;')
    expect(rule('.collapsed .side-collapse')).toContain('margin-left: 8px;')
  })
})
