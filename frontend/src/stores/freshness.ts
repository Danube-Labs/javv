/**
 * The last freshness check of the selected cluster. `ScannerFreshnessBanner` reads and polls it,
 * as before. The state dot of the cluster switcher reads the same result, so no second request
 * to `GET /api/v1/scanners/freshness` goes out (issue 1347).
 */
import { defineStore } from 'pinia'

import type { FreshnessCheck } from '@/system/freshness'

export const useFreshnessStore = defineStore('freshness', {
  state: () => ({ check: { kind: 'pending' } as FreshnessCheck }),
})
