import { logger } from '@/lib/logger'
import { useToastStore } from '@/stores/toast'

const BLOCKED = 'The browser blocked the clipboard, so JAVV did not copy the text. Select the text, then copy it.'

/** Puts `text` on the clipboard, or says with a toast that the browser blocked it: a page on plain
 *  http that is not localhost has no clipboard, and a browser can refuse the write. The caller
 *  shows "Copied" on true. A caller whose text is not on the screen gives its own `blocked` words,
 *  because the user cannot select that text. */
export async function copyText(text: string, blocked: string = BLOCKED): Promise<boolean> {
  try {
    if (!navigator.clipboard) throw new DOMException('no clipboard', 'NotSupportedError')
    await navigator.clipboard.writeText(text)
    return true
  } catch (exc) {
    logger.warn('clipboard_blocked', { reason: exc instanceof DOMException ? exc.name : 'unknown' })
    useToastStore().error(blocked)
    return false
  }
}
