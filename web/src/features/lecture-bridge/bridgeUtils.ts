import { HighlightRestoreItem } from '@sst/lecture-bridge';

export const HIGHLIGHT_BATCH_MAX_BYTES = 24_000;
const ENVELOPE_OVERHEAD_BYTES = 160;
export const READY_TIMEOUT_MS = 15_000;
export const RESTORE_ACK_TIMEOUT_MS = 5_000;
export const MAX_TIMEOUT_DELAY_MS = 2_000_000_000;

export function findScrollContainer(el: HTMLElement | null): HTMLElement | Window {
  let curr = el?.parentElement || null;
  while (curr) {
    try {
      const style = window.getComputedStyle(curr);
      if (
        (style.overflowY === 'auto' || style.overflowY === 'scroll') &&
        curr.scrollHeight > curr.clientHeight
      ) {
        return curr;
      }
    } catch {
      // ignore computedStyle failures
    }
    curr = curr.parentElement;
  }
  return window;
}

function utf8ByteLength(value: string): number {
  if (typeof TextEncoder !== 'undefined') {
    return new TextEncoder().encode(value).length;
  }
  return value.length;
}

export function chunkHighlightRestoreBatches(
  highlights: HighlightRestoreItem[],
  maxBytes = HIGHLIGHT_BATCH_MAX_BYTES
): HighlightRestoreItem[][] {
  if (highlights.length === 0) return [[]];
  const batches: HighlightRestoreItem[][] = [];
  let current: HighlightRestoreItem[] = [];
  let currentBytes = ENVELOPE_OVERHEAD_BYTES;

  for (const item of highlights) {
    const itemBytes = utf8ByteLength(JSON.stringify(item)) + 1;
    if (current.length > 0 && currentBytes + itemBytes > maxBytes) {
      batches.push(current);
      current = [item];
      currentBytes = ENVELOPE_OVERHEAD_BYTES + itemBytes;
    } else {
      current.push(item);
      currentBytes += itemBytes;
    }
  }
  if (current.length > 0) {
    batches.push(current);
  }
  return batches;
}
