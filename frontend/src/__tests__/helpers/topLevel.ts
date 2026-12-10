/** Split a CSS value on the commas between its parts, not on those inside parentheses such as
 * rgb(), drop-shadow() or cubic-bezier(). The parts come back trimmed. */
export function splitTopLevel(value: string): string[] {
  const parts: string[] = []
  let depth = 0
  let cur = ''
  for (const ch of value) {
    if (ch === '(') depth++
    if (ch === ')') depth--
    if (ch === ',' && depth === 0) {
      parts.push(cur.trim())
      cur = ''
    } else cur += ch
  }
  parts.push(cur.trim())
  return parts
}
