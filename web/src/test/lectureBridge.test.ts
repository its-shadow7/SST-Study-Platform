import { describe, it, expect } from 'vitest';
import {
  BRIDGE_PROTOCOL_VERSION,
  isLectureToParentMessage,
  isParentToLectureMessage,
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

  it('enforces runtime payload schemas and directionality for all bridge message types', () => {
    // Valid Lecture -> Parent messages
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:toc',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        sections: [{ sectionId: 's1', title: 'Intro', level: 2 }],
      })
    ).toBe(true);
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:highlight_hover',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        annotationId: 'ann-1',
        rect: { top: 10, left: 20, width: 50, height: 18 },
      })
    ).toBe(true);
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:resize',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        height: 1200,
      })
    ).toBe(true);

    // Invalid Lecture -> Parent payloads
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:highlight_hover',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        annotationId: '',
        rect: { top: 10, left: 20, width: 50, height: 18 },
      })
    ).toBe(false);
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:selection',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        anchor: { sectionId: 's1', blockId: 'b1', selectedText: 'hi', prefix: '', suffix: '', startOffset: -1, endOffset: 2 },
        rect: { top: 0, left: 0, width: 10, height: 10 },
      })
    ).toBe(false);
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:resize',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        height: 999_999,
      })
    ).toBe(false);
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:toc',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        sections: Array.from({ length: 501 }, (_, i) => ({ sectionId: `s${i}`, title: 'T', level: 2 })),
      })
    ).toBe(false);

    // Directionality check + Parent -> Lecture validation
    expect(
      isLectureToParentMessage({
        type: 'sst:bridge:set_theme',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        theme: 'dark',
      })
    ).toBe(false);
    expect(
      isParentToLectureMessage({
        type: 'sst:bridge:set_theme',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        theme: 'dark',
      })
    ).toBe(true);
    expect(
      isParentToLectureMessage({
        type: 'sst:bridge:set_theme',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        theme: 'neon',
      })
    ).toBe(false);
    expect(
      isParentToLectureMessage({
        type: 'sst:bridge:restore_highlights',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        highlights: [
          {
            annotationId: 'ann-1',
            sectionId: 's1',
            blockId: 'b1',
            selectedText: 'ok',
            prefix: '',
            suffix: '',
            startOffset: 0,
            endOffset: 2,
            color: 'purple',
          },
        ],
      })
    ).toBe(false);
  });

  it('enforces integer non-negative anchor offsets with endOffset >= startOffset', () => {
    const baseAnchor = {
      sectionId: 'sec-1',
      blockId: 'blk-1',
      selectedText: 'packet',
      prefix: '',
      suffix: '',
    };
    const selectionMsg = (startOffset: number, endOffset: number) => ({
      type: 'sst:bridge:selection',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      anchor: { ...baseAnchor, startOffset, endOffset },
      rect: { top: 0, left: 0, width: 10, height: 10 },
    });
    const restoreMsg = (startOffset: number, endOffset: number) => ({
      type: 'sst:bridge:restore_highlights',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      highlights: [
        {
          ...baseAnchor,
          annotationId: 'ann-1',
          color: 'yellow',
          startOffset,
          endOffset,
        },
      ],
    });

    // Reject negative, fractional, and end < start
    expect(isLectureToParentMessage(selectionMsg(-1, 5))).toBe(false);
    expect(isLectureToParentMessage(selectionMsg(1.5, 5))).toBe(false);
    expect(isLectureToParentMessage(selectionMsg(0, 4.2))).toBe(false);
    expect(isLectureToParentMessage(selectionMsg(6, 5))).toBe(false);
    expect(isParentToLectureMessage(restoreMsg(6, 5))).toBe(false);
    expect(isParentToLectureMessage(restoreMsg(0.5, 2))).toBe(false);

    // Accept end == start and end > start with integers >= 0
    expect(isLectureToParentMessage(selectionMsg(4, 4))).toBe(true);
    expect(isLectureToParentMessage(selectionMsg(0, 6))).toBe(true);
    expect(isParentToLectureMessage(restoreMsg(4, 4))).toBe(true);
    expect(isParentToLectureMessage(restoreMsg(0, 6))).toBe(true);
  });
});
