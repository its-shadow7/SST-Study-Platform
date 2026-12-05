import { describe, it, expect } from 'vitest';
import {
  BRIDGE_PROTOCOL_VERSION,
  isValidBridgeMessage,
  restoreHighlightsInRoot,
  HighlightRestoreItem,
} from '@sst/lecture-bridge';

describe('SST Lecture Bridge Protocol & Anchoring', () => {
  it('validates protocol v1 messages and rejects invalid/oversized payloads', () => {
    expect(
      isValidBridgeMessage({
        type: 'sst:bridge:ready',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
      })
    ).toBe(true);

    expect(
      isValidBridgeMessage({
        type: 'sst:bridge:ready',
        protocolVersion: 99,
      })
    ).toBe(false);

    expect(
      isValidBridgeMessage({
        type: 'sst:bridge:unknown_type',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
      })
    ).toBe(false);

    expect(
      isValidBridgeMessage({
        type: 'sst:bridge:interaction',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        componentId: 'lab',
        eventName: 'huge',
        detail: { blob: 'x'.repeat(40_000) },
      })
    ).toBe(false);
  });

  it('restores unique and context-disambiguated highlights and marks ambiguous/missing ones detached', () => {
    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-1">
        <article data-sst-block-id="blk-1">
          <p>First pass: packet arrives at router A. Second pass: packet arrives at router B.</p>
          <p>Ambiguous token repeated. Ambiguous token repeated.</p>
          <div data-sst-no-annotate>Interactive widget text</div>
        </article>
      </section>
    `;

    const items: HighlightRestoreItem[] = [
      {
        annotationId: 'ann-second',
        sectionId: 'sec-1',
        blockId: 'blk-1',
        selectedText: 'packet arrives',
        prefix: 'Second pass: ',
        suffix: ' at router B.',
        startOffset: 54,
        endOffset: 68,
        color: 'blue',
      },
      {
        annotationId: 'ann-ambiguous',
        sectionId: 'sec-1',
        blockId: 'blk-1',
        selectedText: 'Ambiguous token',
        prefix: '',
        suffix: '',
        startOffset: 0,
        endOffset: 15,
        color: 'yellow',
      },
      {
        annotationId: 'ann-missing',
        sectionId: 'sec-1',
        blockId: 'blk-1',
        selectedText: 'nonexistent phrase',
        prefix: '',
        suffix: '',
        startOffset: 0,
        endOffset: 18,
        color: 'green',
      },
    ];

    const result = restoreHighlightsInRoot(root, items);
    expect(result.anchoredIds).toEqual(['ann-second']);
    expect(result.detachedIds).toEqual(['ann-ambiguous', 'ann-missing']);

    const marks = root.querySelectorAll('mark.sst-highlight');
    expect(marks).toHaveLength(1);
    expect(marks[0].getAttribute('data-sst-annotation-id')).toBe('ann-second');
    expect(marks[0].getAttribute('data-sst-hl-color')).toBe('blue');
    expect(marks[0].nextSibling?.textContent).toContain('at router B.');
  });
});
