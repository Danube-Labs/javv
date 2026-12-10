/**
 * The state dot of the selected cluster in the cluster switcher (issue 1347, comment 7544843033).
 * It reads the data of the two banners, so the dot never says more than they do:
 * - gray after the retirement;
 * - amber while the cluster retires soon, or is past its date and not yet retired;
 * - red when a scanner is silent past the freshness window (the rule of the freshness banner);
 * - green in the other cases.
 * It is gray too while the freshness read is not back or has failed: a dot that showed green with
 * no data said that a silent cluster was fine.
 */
import { checkRows, silentRows, type FreshnessCheck } from './freshness'
import type { RetirementStatus } from './retirement'

export type ClusterDot = 'ok' | 'silent' | 'retiring' | 'none'

export function clusterDot(retirement: RetirementStatus, check: FreshnessCheck, thresholdS: number): ClusterDot {
  if (retirement.kind === 'retired') return 'none'
  if (retirement.kind !== 'active') return 'retiring'
  if (check.kind === 'pending' || check.kind === 'failed') return 'none'
  return silentRows(checkRows(check), thresholdS).length > 0 ? 'silent' : 'ok'
}
