/**
 * Minting a token for a cluster JAVV has not seen yet (issue 817, finding 1). A cluster is listed
 * once its first token exists, so a fresh install has nothing to pick: the mint dialog offers
 * "New cluster…", which takes a typed cluster ID checked against the backend's own rule.
 */
import { type DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as sdk from '@/api/generated'
import { useAuthStore } from '@/stores/auth'
import { useClusterStore } from '@/stores/cluster'
import TokensView from '@/views/settings/TokensView.vue'
import { CLUSTER_ID, mintClusterId, NEW_CLUSTER } from '@/views/settings/tokensForm'

import { bodyRows, nextPage, pagerText, pickRowsPerPage } from './helpers/pager'

vi.mock('@/api/generated', async (importOriginal) =>
  (await import('./helpers/mockSdk')).mockSdk(importOriginal, {
    listClustersApiV1ClustersGet: vi.fn<() => Promise<unknown>>(),
    listTokensApiV1AdminTokensGet: vi.fn<() => Promise<unknown>>(),
    mintApiV1AdminTokensPost: vi.fn<() => Promise<unknown>>(),
    revokeApiV1AdminTokensTokenIdRevokePost: vi.fn<() => Promise<unknown>>(),
  }),
)

/** A cell of the list with its two lines as one text. */
function dayTime(cell: DOMWrapper<Element>): string {
  const time = cell.find('.when-time')
  return time.exists() ? `${cell.text().slice(0, -time.text().length).trim()}, ${time.text()}` : cell.text()
}

const UID = '4f0c2a9e-71d3-4b8e-9a51-0c6e2d7f3b18'

describe('mintClusterId', () => {
  it('passes a picked cluster through', () => {
    expect(mintClusterId('alpha', '')).toBe('alpha')
    expect(mintClusterId('', '')).toBeNull()
  })

  it('takes the typed id for a new cluster, trimmed, once it is well-formed', () => {
    expect(mintClusterId(NEW_CLUSTER, `  ${UID} `)).toBe(UID)
    expect(mintClusterId(NEW_CLUSTER, '')).toBeNull()
    expect(mintClusterId(NEW_CLUSTER, 'My-Cluster')).toBeNull() // uppercase
    expect(mintClusterId(NEW_CLUSTER, '-abcdefgh')).toBeNull() // leading dash
    expect(mintClusterId(NEW_CLUSTER, 'abcdefg')).toBeNull() // 7 characters
    expect(mintClusterId(NEW_CLUSTER, 'a'.repeat(64))).toBe('a'.repeat(64))
    expect(mintClusterId(NEW_CLUSTER, 'a'.repeat(65))).toBeNull()
  })

  it('never takes the choice marker for a cluster id', () => {
    expect(CLUSTER_ID.test(NEW_CLUSTER)).toBe(false)
  })

  it('is the server rule: the pattern equals the backend one', () => {
    const source = readFileSync(resolve(process.cwd(), '..', 'backend/src/backend/core/identifiers.py'), 'utf8')
    expect(/^CLUSTER_ID_RE = re\.compile\(r"(.+)"\)$/m.exec(source)?.[1]).toBe(CLUSTER_ID.source)
  })
})

describe('the mint dialog', () => {
  const row = (cluster_id: string) => ({
    cluster_id,
    cluster_name: cluster_id,
    retired: false,
    last_scan_at: null,
    silent_since: null,
    warns_at: null,
    retires_at: null,
    delete_started: false,
    retirement_mode: null,
  })
  let listed: ReturnType<typeof row>[] = []

  async function mountTokens(clusters: string[]) {
    useAuthStore().user = { username: 'admin', capabilities: ['can_manage_tokens'] } as never
    listed = clusters.map(row)
    vi.mocked(sdk.listClustersApiV1ClustersGet).mockImplementation((async () => ({
      response: { ok: true },
      data: { clusters: listed },
    })) as never)
    vi.mocked(sdk.listTokensApiV1AdminTokensGet).mockResolvedValue({
      response: { ok: true },
      data: { total: 0, tokens: [] },
    } as never)
    await useClusterStore().fetchClusters(null)
    const w = mount(TokensView)
    await flushPromises()
    await w.findAll('button').find((b) => b.text().startsWith('Create token'))!.trigger('click')
    await flushPromises()
    return w
  }
  const mintButton = (w: ReturnType<typeof mount>) =>
    w.findAll('.modal-actions button').find((b) => b.text().startsWith('Create'))!

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('the button has the control size and says Create token, and the window says create (issue 1140)', async () => {
    const w = await mountTokens([])
    const open = w.findAll('button').find((b) => b.text() === 'Create token' && !b.element.closest('.modal'))!
    expect(open.classes()).toContain('ui-btn--control')
    expect(w.get('[role="dialog"]').attributes('aria-label')).toBe('Create a scanner token')
    expect(w.text()).not.toMatch(/\bMint/)
  })

  it('on a fresh install, opens on a new cluster with the ID field and the command', async () => {
    const w = await mountTokens([])
    expect(w.findAll('select#mint-cluster option').map((o) => o.text())).toEqual(['New cluster…'])
    expect((w.get('select#mint-cluster').element as HTMLSelectElement).value).toBe(NEW_CLUSTER)
    expect(w.get('label[for="mint-cluster-id"]').text()).toContain('Cluster ID')
    expect(w.text()).toContain("kubectl get namespace kube-system -o jsonpath='{.metadata.uid}'")
    expect(mintButton(w).attributes('disabled')).toBeDefined()
    expect(w.find('.modal-error').exists()).toBe(false) // empty is unfinished, not wrong
  })

  it('names a malformed id and keeps Mint off', async () => {
    const w = await mountTokens([])
    await w.get('#mint-cluster-id').setValue('My-Cluster')
    expect(w.get('.modal-error').text()).toMatch(/8 to 64 characters: lowercase letters, digits and dashes/)
    expect(w.get('#mint-cluster-id').attributes('aria-invalid')).toBe('true')
    expect(mintButton(w).attributes('disabled')).toBeDefined()
  })

  it('mints for the typed id, then lists the new cluster without a reload', async () => {
    vi.mocked(sdk.mintApiV1AdminTokensPost).mockImplementation((async () => {
      listed = [row(UID)] // the token is what lists the cluster
      return { response: { ok: true, status: 201 }, data: { id: 't1', token: 'raw' } }
    }) as never)
    const w = await mountTokens([])
    await w.get('#mint-cluster-id').setValue(UID)
    expect(mintButton(w).attributes('disabled')).toBeUndefined()
    await mintButton(w).trigger('click')
    await flushPromises()
    expect(sdk.mintApiV1AdminTokensPost).toHaveBeenCalledWith(
      expect.objectContaining({ body: { cluster_id: UID, scanner: 'trivy', scope: 'push:findings' } }),
    )
    expect(w.text()).toContain('Copy this token now')
    expect(useClusterStore().clusters.map((c) => c.cluster_id)).toEqual([UID])
    expect(useClusterStore().selectedId).toBe(UID)
  })

  it('with clusters listed, offers New cluster… after them and opens on the selected one', async () => {
    const w = await mountTokens(['alpha', 'beta'])
    expect(w.findAll('select#mint-cluster > option').map((o) => o.text())).toEqual([
      'alpha',
      'beta',
      'New cluster…',
    ])
    expect((w.get('select#mint-cluster').element as HTMLSelectElement).value).toBe('alpha')
    expect(w.find('#mint-cluster-id').exists()).toBe(false)
    await w.get('select#mint-cluster').setValue(NEW_CLUSTER)
    expect(w.find('#mint-cluster-id').exists()).toBe(true)
  })

  it('minting for a listed cluster does not re-read the cluster list', async () => {
    vi.mocked(sdk.mintApiV1AdminTokensPost).mockResolvedValue({
      response: { ok: true, status: 201 },
      data: { id: 't1', token: 'raw' },
    } as never)
    const w = await mountTokens(['alpha'])
    const reads = vi.mocked(sdk.listClustersApiV1ClustersGet).mock.calls.length
    await mintButton(w).trigger('click')
    await flushPromises()
    expect(sdk.mintApiV1AdminTokensPost).toHaveBeenCalledWith(
      expect.objectContaining({ body: { cluster_id: 'alpha', scanner: 'trivy', scope: 'push:findings' } }),
    )
    expect(vi.mocked(sdk.listClustersApiV1ClustersGet).mock.calls.length).toBe(reads)
  })

  const scopeButtons = (w: ReturnType<typeof mount>) => w.findAll('[role="group"][aria-label="Scope"] button')
  const pressed = (w: ReturnType<typeof mount>) =>
    scopeButtons(w).filter((b) => b.attributes('aria-pressed') === 'true').map((b) => b.text())

  it.each([
    ['Images', 'push:findings', false],
    ['Hosts', 'push:hosts', true],
    ['Images and hosts', 'push:findings push:hosts', false],
  ])('the scope %s makes a token with %s (issue 1458)', async (label, scope, expires) => {
    vi.mocked(sdk.mintApiV1AdminTokensPost).mockResolvedValue({
      response: { ok: true, status: 201 },
      data: { id: 't1', token: 'raw' },
    } as never)
    const w = await mountTokens(['alpha'])
    expect(scopeButtons(w).map((b) => b.text())).toEqual(['Images', 'Hosts', 'Images and hosts'])
    await scopeButtons(w).find((b) => b.text() === label)!.trigger('click')
    expect(pressed(w)).toEqual([label])
    if (expires) {
      await w.get('#mint-expiry-date').setValue('2999-01-02')
      await w.get('#mint-expiry-time').setValue('18:45')
    }
    const expiry = expires ? { expiry: new Date('2999-01-02T18:45').toISOString() } : {}
    await mintButton(w).trigger('click')
    await flushPromises()
    expect(sdk.mintApiV1AdminTokensPost).toHaveBeenCalledWith(
      expect.objectContaining({ body: { cluster_id: 'alpha', scanner: 'trivy', scope, ...expiry } }),
    )
  })

  it('each new window starts with the scope Images, the scope of a token for a JAVV scanner', async () => {
    const w = await mountTokens(['alpha'])
    expect(pressed(w)).toEqual(['Images'])
    expect(w.findAll('.modal .ui-fld-label').map((f) => f.text())).toContain(
      'Scope (What the scanner can send with this token.)',
    )
    await scopeButtons(w)[1]!.trigger('click')
    await w.findAll('.modal-actions button').find((b) => b.text() === 'Cancel')!.trigger('click')
    await w.findAll('button').find((b) => b.text() === 'Create token')!.trigger('click')
    expect(pressed(w)).toEqual(['Images'])
  })
})

describe('the row actions (issue 984)', () => {
  const token = (id: string, over: Record<string, unknown>) => ({
    id,
    cluster_id: 'c-1',
    scanner: 'trivy',
    scope: null,
    created_by: 'admin',
    created_at: '2026-10-01T00:00:00+00:00',
    expiry: null,
    disabled: false,
    last_ingest_at: null,
    last_host_ingest_at: null,
    ...over,
  })

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('Rotate shows on an active token only: the new token would take a past expiry', async () => {
    useAuthStore().user = { username: 'admin', capabilities: ['can_manage_tokens'] } as never
    vi.mocked(sdk.listClustersApiV1ClustersGet).mockResolvedValue({
      response: { ok: true },
      data: { clusters: [] },
    } as never)
    vi.mocked(sdk.listTokensApiV1AdminTokensGet).mockResolvedValue({
      response: { ok: true },
      data: {
        total: 3,
        tokens: [
          token('t-live', { expiry: '2999-01-01T00:00:00+00:00' }),
          token('t-old', { expiry: '2020-01-01T00:00:00+00:00' }),
          token('t-off', { disabled: true }),
        ],
      },
    } as never)
    const w = mount(TokensView)
    await flushPromises()
    const actions = w.findAll('tbody tr').map((tr) =>
      tr.findAll('.row-actions button').map((b) => b.text()),
    )
    expect(actions).toEqual([['Rotate', 'Revoke'], ['Revoke'], []])
    await w.find('.row-actions button').trigger('click')
    expect(w.get('.confirm-copy').text()).toContain('a new token with the same scope and expiry.')
  })

  it('the list shows the scope in words, and the newest push with the two times as its title (issue 1458)', async () => {
    useAuthStore().user = { username: 'admin', capabilities: ['can_manage_tokens'] } as never
    vi.mocked(sdk.listClustersApiV1ClustersGet).mockResolvedValue({
      response: { ok: true },
      data: { clusters: [] },
    } as never)
    vi.mocked(sdk.listTokensApiV1AdminTokensGet).mockResolvedValue({
      response: { ok: true },
      data: {
        total: 3,
        tokens: [
          token('t-hosts', { scope: 'push:hosts', last_host_ingest_at: '2026-10-02T08:00:00' }),
          token('t-two', {
            scope: 'push:findings push:hosts',
            last_ingest_at: '2026-10-01T08:00:00',
            last_host_ingest_at: '2026-10-03T08:00:00',
          }),
          token('t-new', { scope: 'push:findings' }),
        ],
      },
    } as never)
    const w = mount(TokensView)
    await flushPromises()
    const cells = w.findAll('tbody tr').map((tr) => tr.findAll('td'))
    expect(cells.map((td) => [td[2]!.text(), dayTime(td[5]!), td[5]!.attributes('title')])).toEqual([
      ['hosts', '2 Oct 2026, 08:00', 'Images: never. Hosts: 2 Oct 2026, 08:00.'],
      ['images, hosts', '3 Oct 2026, 08:00', 'Images: 1 Oct 2026, 08:00. Hosts: 3 Oct 2026, 08:00.'],
      ['images', '-', 'Images: never. Hosts: never.'],
    ])
  })
})

describe('the times of the list (issue 1458)', () => {
  it('Created and Expiry show the day with its time under it, in the time zone of the browser', async () => {
    setActivePinia(createPinia())
    useAuthStore().user = { username: 'admin', capabilities: ['can_manage_tokens'] } as never
    vi.mocked(sdk.listClustersApiV1ClustersGet).mockResolvedValue({
      response: { ok: true },
      data: { clusters: [] },
    } as never)
    const token = {
      cluster_id: 'c-1',
      scanner: 'trivy',
      scope: 'push:findings',
      created_by: 'admin',
      disabled: false,
      last_ingest_at: null,
      last_host_ingest_at: null,
    }
    vi.mocked(sdk.listTokensApiV1AdminTokensGet).mockResolvedValue({
      response: { ok: true },
      data: {
        total: 2,
        tokens: [
          { ...token, id: 't-1', created_at: '2026-10-01T00:30:00', expiry: '2999-01-02T23:30:00' },
          { ...token, id: 't-2', created_at: null, expiry: null },
        ],
      },
    } as never)
    const w = mount(TokensView)
    await flushPromises()
    const cells = w.findAll('tbody tr').map((tr) => tr.findAll('td').slice(3, 5))
    // near midnight, a day in UTC is another day
    expect(cells.map((td) => td.map(dayTime))).toEqual([
      ['1 Oct 2026, 00:30', '2 Jan 2999, 23:30'],
      ['-', 'never'],
    ])
    // the title is the value of the API, which has its time zone
    expect(cells.map((td) => td.map((c) => c.attributes('title')))).toEqual([
      ['2026-10-01T00:30:00', '2999-01-02T23:30:00'],
      [undefined, undefined],
    ])
  })
})

describe('paging (issue 1190, row 13)', () => {
  const token = (i: number) => ({
    id: `t-${String(i).padStart(2, '0')}`,
    cluster_id: 'c-1',
    scanner: 'trivy',
    scope: null,
    created_by: 'admin',
    created_at: '2026-10-01T00:00:00+00:00',
    expiry: null,
    disabled: false,
    last_ingest_at: null,
    last_host_ingest_at: null,
  })

  async function mountWith(n: number) {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    useAuthStore().user = { username: 'admin', capabilities: ['can_manage_tokens'] } as never
    vi.mocked(sdk.listClustersApiV1ClustersGet).mockResolvedValue({
      response: { ok: true },
      data: { clusters: [] },
    } as never)
    // each read answers with a new list, as the server does
    vi.mocked(sdk.listTokensApiV1AdminTokensGet).mockImplementation((async () => ({
      response: { ok: true },
      data: { total: n, tokens: Array.from({ length: n }, (_, i) => token(i)) },
    })) as never)
    const w = mount(TokensView, { attachTo: document.body })
    await flushPromises()
    return w
  }

  it('a new number of rows per page shows page 1 with that number of rows', async () => {
    const w = await mountWith(30)
    expect(pagerText(w)).toBe('Rows 1 to 10 of 30')
    await nextPage(w)
    expect(pagerText(w)).toBe('Rows 11 to 20 of 30')
    await pickRowsPerPage(w, 25)
    expect(pagerText(w)).toBe('Rows 1 to 25 of 30')
    expect(bodyRows(w)).toBe(25)
    w.unmount()
  })

  it('a revoke on page 2 reads the list again and stays on page 2', async () => {
    vi.mocked(sdk.revokeApiV1AdminTokensTokenIdRevokePost).mockResolvedValue({ response: { ok: true } } as never)
    const w = await mountWith(30)
    await nextPage(w)
    const row = w.findAll('tbody tr')[5]! // the sixth row of page 2: t-15
    await row.findAll('button').find((b) => b.text() === 'Revoke')!.trigger('click')
    await w.findAll('.modal-actions button').find((b) => b.text() === 'Revoke')!.trigger('click')
    await flushPromises()
    expect(sdk.revokeApiV1AdminTokensTokenIdRevokePost).toHaveBeenCalledWith(
      expect.objectContaining({ path: { token_id: 't-15' } }),
    )
    expect(sdk.listTokensApiV1AdminTokensGet).toHaveBeenCalledTimes(2)
    expect(pagerText(w)).toBe('Rows 11 to 20 of 30')
    w.unmount()
  })
})
