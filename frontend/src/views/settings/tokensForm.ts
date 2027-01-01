/**
 * Token panel logic (§13.5) — pure, unit-tested. Status is derived, never stored: revoked wins
 * (`disabled` is the server truth), then a past `expiry` reads expired (ingest 401s on it), else
 * active. Mint expiry: the `datetime-local` string parses in the ADMIN'S local zone and ships as
 * ISO — the backend re-validates future-ness (contract guard mirrors its rule, omit-not-emit).
 */
import type { MintRequest } from '@/api/generated'

export interface TokenRow {
  id: string
  cluster_id: string
  scanner: string
  scope: string | null
  created_by: string | null
  created_at: string | null
  expiry: string | null
  disabled: boolean | null
  last_ingest_at: string | null
  last_host_ingest_at: string | null
}

export type TokenScope = NonNullable<MintRequest['scope']>

/** What a token can send (issue 1458): the label in the window, and the words in the list. The key
 * is the type of the API, so the type check fails for a scope that this list does not have. */
const SCOPE_WORDS: Record<TokenScope, { label: string; short: string }> = {
  'push:findings': { label: 'Images', short: 'images' },
  'push:hosts': { label: 'Hosts', short: 'hosts' },
  'push:findings push:hosts': { label: 'Images and hosts', short: 'images, hosts' },
}

export const TOKEN_SCOPES = Object.entries(SCOPE_WORDS).map(([value, words]) => ({
  value: value as TokenScope,
  ...words,
}))

/** The scope in the list: the API value of the two kinds pushed the buttons of a row out of the
 * card. A value that this build does not know shows as it is. */
export const scopeLabel = (scope: string): string => TOKEN_SCOPES.find((s) => s.value === scope)?.short ?? scope

/** The time of the newest push, of an image or of a host. JAVV keeps the two times apart. */
export function lastUsed(row: Pick<TokenRow, 'last_ingest_at' | 'last_host_ingest_at'>): string | null {
  const { last_ingest_at: image, last_host_ingest_at: host } = row
  // a backend of 0.10.4 does not send the time of the hosts
  if (image == null || host == null) return image ?? host ?? null
  return new Date(host) > new Date(image) ? host : image
}

export type TokenStatus = 'active' | 'expired' | 'revoked'

export function tokenStatus(row: Pick<TokenRow, 'disabled' | 'expiry'>, now: Date): TokenStatus {
  if (row.disabled) return 'revoked'
  if (row.expiry !== null && new Date(row.expiry) <= now) return 'expired'
  return 'active'
}

export const TOKEN_STATUS_TONE = { active: 'ok', expired: 'warn', revoked: 'muted' } as const

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/

/** The UiDateTime halves → the mint body's expiry. Distinguishes the three cases so a
 * half-filled pair can never silently mean "no expiry": both halves empty = `omit`; a valid
 * FUTURE local datetime = `iso`; anything else (half-filled, malformed HH:mm, past) =
 * `invalid` — and an invalid expiry never rides the request (the 422 is unreachable). */
export function mintExpiry(
  parts: { date: string; time: string },
  now: Date,
): { kind: 'omit' } | { kind: 'iso'; iso: string } | { kind: 'invalid' } {
  if (parts.date === '' && parts.time === '') return { kind: 'omit' }
  if (parts.date === '' || !HHMM.test(parts.time)) return { kind: 'invalid' }
  const parsed = new Date(`${parts.date}T${parts.time}`) // the admin's local zone, by design
  if (Number.isNaN(parsed.getTime()) || parsed <= now) return { kind: 'invalid' }
  return { kind: 'iso', iso: parsed.toISOString() }
}

/** The mint picker's "New cluster…" choice. A `+` can never start a cluster id, so it cannot
 * collide with a listed one. */
export const NEW_CLUSTER = '+new'

/** Mirrors the backend's `CLUSTER_ID_RE` (`core/identifiers.py`; a spec pins the two), so a typed
 * id the API would 422 never rides the mint. */
export const CLUSTER_ID = /^[a-z0-9][a-z0-9-]{7,63}$/

export const CLUSTER_ID_PROBLEM =
  'A cluster ID has 8 to 64 characters: lowercase letters, digits and dashes. The first character is a letter or a digit.'

/** The cluster a mint targets: the picked one, or the typed id once it is well-formed. */
export function mintClusterId(choice: string, typed: string): string | null {
  if (choice !== NEW_CLUSTER) return choice === '' ? null : choice
  const id = typed.trim()
  return CLUSTER_ID.test(id) ? id : null
}
