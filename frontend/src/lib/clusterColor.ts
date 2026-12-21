/** The tone of a cluster (issue 1409, operator ruling 2026-12-21, option A3): one of the 8 deep
 *  tones `--cluster-1` to `--cluster-8` of tokens.css, picked from the `cluster_id`. The same ID
 *  gives the same tone on each screen, for each user and after a reload, and a rename keeps it.
 *  The tone names which cluster it is. It never encodes a severity or a state. With 8 tones, two
 *  clusters can share one, and from the ninth cluster two always do. */
export const CLUSTER_TONES = 8

/** FNV-1a (32 bit) over the UTF-16 code units of the ID, then the rest of a division by 8, from 1. */
export function clusterTone(clusterId: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < clusterId.length; i++) {
    h ^= clusterId.charCodeAt(i)
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return (h % CLUSTER_TONES) + 1
}

/** The class of base.css that sets `--cl` to the tone of the cluster, for the element and its
 *  children: the glyph takes it as its fill, and a cluster card as the band of its head. */
export const clusterToneClass = (clusterId: string): string => `cl-tone-${clusterTone(clusterId)}`
