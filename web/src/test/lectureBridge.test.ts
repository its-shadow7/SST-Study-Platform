import { describe, it, expect } from 'vitest';
import {
  BRIDGE_PROTOCOL_VERSION,
  computeSelectionAnchor,
  collectBlockTextNodes,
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

  it('maps repeated identical phrases to their exact selected occurrence (not first indexOf)', () => {
    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-1">
        <article data-sst-block-id="blk-rep">
          <p>First time: gradient step. Second time: gradient step. Third time: gradient step.</p>
        </article>
      </section>
    `;

    const sectionEl = root.querySelector('section') as HTMLElement;
    const blockEl = root.querySelector('article') as HTMLElement;
    const textNode = blockEl.querySelector('p')!.firstChild as Text;
    const nodeText = textNode.nodeValue!;
    const blockFullText = collectBlockTextNodes(blockEl).fullText;
    const nodeSecondIdx = nodeText.indexOf('gradient step', nodeText.indexOf('gradient step') + 1);
    const nodeThirdIdx = nodeText.indexOf('gradient step', nodeSecondIdx + 1);
    const blockSecondIdx = blockFullText.indexOf('gradient step', blockFullText.indexOf('gradient step') + 1);
    const blockThirdIdx = blockFullText.indexOf('gradient step', blockSecondIdx + 1);

    const range2 = document.createRange();
    range2.setStart(textNode, nodeSecondIdx);
    range2.setEnd(textNode, nodeSecondIdx + 'gradient step'.length);
    const anchor2 = computeSelectionAnchor(root, blockEl, sectionEl, range2);
    expect(anchor2).not.toBeNull();
    expect(anchor2!.startOffset).toBe(blockSecondIdx);
    expect(anchor2!.endOffset).toBe(blockSecondIdx + 'gradient step'.length);
    expect(anchor2!.prefix).toContain('Second time: ');

    const range3 = document.createRange();
    range3.setStart(textNode, nodeThirdIdx);
    range3.setEnd(textNode, nodeThirdIdx + 'gradient step'.length);
    const anchor3 = computeSelectionAnchor(root, blockEl, sectionEl, range3);
    expect(anchor3!.startOffset).toBe(blockThirdIdx);
    expect(anchor3!.prefix).toContain('Third time: ');

    // Round-trip highlight restoration highlights only the 2nd occurrence
    const restoreRes = restoreHighlightsInRoot(root, [
      { ...anchor2!, annotationId: 'ann-2nd', color: 'green' },
    ]);
    expect(restoreRes.anchoredIds).toEqual(['ann-2nd']);
    const mark = root.querySelector('mark.sst-highlight')!;
    expect(mark.previousSibling?.textContent).toContain('Second time: ');
  });

  it('computes exact offsets across nested inline elements, cross-element boundaries, and line breaks', () => {
    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-nested">
        <article data-sst-block-id="blk-nested">
          <p>Intro text before <strong>bold <code>code</code>\n  span</strong> and <em>italic tail</em> end.</p>
        </article>
      </section>
    `;

    const sectionEl = root.querySelector('section') as HTMLElement;
    const blockEl = root.querySelector('article') as HTMLElement;
    const { fullText } = collectBlockTextNodes(blockEl);
    const pEl = blockEl.querySelector('p')!;
    const codeText = pEl.querySelector('code')!.firstChild as Text;
    const emText = pEl.querySelector('em')!.firstChild as Text;

    // Select starting inside <code> with leading space inside <strong> and ending inside <em>
    const range = document.createRange();
    range.setStart(pEl.querySelector('strong')!.firstChild as Text, 4); // starts at ' ' before 'code'
    range.setEnd(emText, 'italic'.length);

    const anchor = computeSelectionAnchor(root, blockEl, sectionEl, range);
    expect(anchor).not.toBeNull();
    expect(anchor!.selectedText).toBe('code\n  span and italic');
    expect(fullText.slice(anchor!.startOffset, anchor!.endOffset)).toBe(anchor!.selectedText);

    // Round-trip highlight restoration wraps the exact multi-node range
    const restoreRes = restoreHighlightsInRoot(root, [
      { ...anchor!, annotationId: 'ann-cross', color: 'blue' },
    ]);
    expect(restoreRes.anchoredIds).toEqual(['ann-cross']);
    const marks = root.querySelectorAll('mark.sst-highlight[data-sst-annotation-id="ann-cross"]');
    const wrappedText = Array.from(marks).map((m) => m.textContent).join('');
    expect(wrappedText).toBe('code\n  span and italic');
    expect(codeText.nodeValue).toBe('code');
  });

  it('maps element-level Range boundaries accurately without indexOf collisions', () => {
    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-elem">
        <article data-sst-block-id="blk-elem">
          <p>alpha</p>
          <p>alpha</p>
        </article>
      </section>
    `;

    const sectionEl = root.querySelector('section') as HTMLElement;
    const blockEl = root.querySelector('article') as HTMLElement;
    const secondP = blockEl.querySelectorAll('p')[1];
    const range = document.createRange();
    range.selectNodeContents(secondP);

    const anchor = computeSelectionAnchor(root, blockEl, sectionEl, range);
    expect(anchor).not.toBeNull();
    expect(anchor!.selectedText).toBe('alpha');
    expect(anchor!.startOffset).toBeGreaterThan(5);
    expect(anchor!.prefix).toContain('alpha');
  });

  it('preserves line breaks across <br> and excludes KaTeX MathML duplicates', () => {
    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-br">
        <article data-sst-block-id="blk-br">
          <p>line one<br>line two <span class="katex"><span class="katex-mathml"><annotation>x^2</annotation></span><span class="katex-html">x2</span></span></p>
        </article>
      </section>
    `;

    const sectionEl = root.querySelector('section') as HTMLElement;
    const blockEl = root.querySelector('article') as HTMLElement;
    const { fullText } = collectBlockTextNodes(blockEl);
    expect(fullText.trim()).toBe('line one\nline two x2');
    expect(fullText).not.toContain('x^2');

    const pEl = blockEl.querySelector('p')!;
    const range = document.createRange();
    range.setStart(pEl.firstChild as Text, 5); // 'one'
    range.setEnd(pEl.childNodes[2] as Text, 8); // 'line two'
    const anchor = computeSelectionAnchor(root, blockEl, sectionEl, range);
    expect(anchor).not.toBeNull();
    expect(anchor!.selectedText).toBe('one\nline two');

    const restoreRes = restoreHighlightsInRoot(root, [
      { ...anchor!, annotationId: 'ann-br', color: 'yellow' },
    ]);
    expect(restoreRes.anchoredIds).toEqual(['ann-br']);
  });

  it('keeps multi-batch and overlapping highlights flat without nested <mark> elements and cleans up individually', () => {
    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-ov">
        <article data-sst-block-id="blk-ov">
          <p>The TCP three-way handshake ensures reliable connection setup before data flows.</p>
        </article>
      </section>
    `;

    const firstRes = restoreHighlightsInRoot(root, [
      {
        annotationId: 'ann-outer',
        sectionId: 'sec-ov',
        blockId: 'blk-ov',
        selectedText: 'TCP three-way handshake ensures',
        prefix: 'The ',
        suffix: ' reliable connection setup',
        startOffset: 4,
        endOffset: 35,
        color: 'yellow',
      },
    ]);
    expect(firstRes.anchoredIds).toEqual(['ann-outer']);

    // Second batch appends an overlapping highlight inside ann-outer
    const secondRes = restoreHighlightsInRoot(
      root,
      [
        {
          annotationId: 'ann-inner',
          sectionId: 'sec-ov',
          blockId: 'blk-ov',
          selectedText: 'three-way handshake',
          prefix: 'The TCP ',
          suffix: ' ensures reliable',
          startOffset: 8,
          endOffset: 27,
          color: 'blue',
          hasNote: true,
        },
      ],
      { append: true }
    );
    expect(secondRes.anchoredIds).toEqual(['ann-inner']);
    // Must NEVER produce nested <mark> elements inside <mark>
    expect(root.querySelectorAll('mark mark').length).toBe(0);

    const flatMarks = Array.from(root.querySelectorAll<HTMLElement>('mark.sst-highlight'));
    expect(flatMarks.map((m) => m.textContent).join('')).toBe('TCP three-way handshake ensures');
    const sharedMark = flatMarks.find((m) => m.textContent === 'three-way handshake');
    expect(sharedMark).toBeTruthy();
    expect(sharedMark!.getAttribute('data-sst-overlapping-ids')).toBe('ann-outer,ann-inner');

    // Moving ann-inner in append mode must remove ann-inner from shared mark without unwrapping ann-outer
    restoreHighlightsInRoot(
      root,
      [
        {
          annotationId: 'ann-inner',
          sectionId: 'sec-ov',
          blockId: 'blk-ov',
          selectedText: 'connection setup',
          prefix: 'reliable ',
          suffix: ' before data',
          startOffset: 45,
          endOffset: 61,
          color: 'green',
        },
      ],
      { append: true }
    );
    expect(root.querySelectorAll('mark mark').length).toBe(0);
    const outerMarks = Array.from(
      root.querySelectorAll('mark.sst-highlight[data-sst-annotation-id="ann-outer"]')
    );
    expect(outerMarks.map((m) => m.textContent).join('')).toBe('TCP three-way handshake ensures');
  });

  it('initLectureBridge emits ready pre-init, sends toc/resize over MessagePort on init, deduplicates unchanged resize, and emits scroll_request', async () => {
    const { initLectureBridge } = await import('@sst/lecture-bridge');
    const originalParent = window.parent;
    const originalScrollHeightDesc = Object.getOwnPropertyDescriptor(
      document.documentElement,
      'scrollHeight'
    );
    const sentToParent: any[] = [];
    Object.defineProperty(window, 'parent', {
      configurable: true,
      value: {
        postMessage: (msg: any) => sentToParent.push(msg),
      },
    });
    Object.defineProperty(document.documentElement, 'scrollHeight', {
      configurable: true,
      value: 2400,
    });

    const root = document.createElement('div');
    root.setAttribute('data-sst-lecture-root', '');
    root.innerHTML = `
      <section data-sst-section-id="sec-1"><h2>Intro</h2><article data-sst-block-id="b1"><p>Alpha beta gamma</p></article></section>
      <section data-sst-section-id="sec-2"><h2>Deep Dive</h2><article data-sst-block-id="b2"><p>Delta epsilon</p></article></section>
    `;
    Object.defineProperty(root.querySelectorAll('section')[1], 'offsetTop', {
      configurable: true,
      value: 420,
    });
    document.body.appendChild(root);

    const handle = initLectureBridge();
    try {
      expect(sentToParent.some((m) => m.type === 'sst:bridge:ready')).toBe(true);
      expect(sentToParent.filter((m) => m.type === 'sst:bridge:toc').length).toBe(0);
      expect(sentToParent.filter((m) => m.type === 'sst:bridge:resize').length).toBe(0);

      // Connect MessageChannel via sst:bridge:init -> toc and resize MUST be sent over MessagePort
      const channel = new MessageChannel();
      const portMsgs: any[] = [];
      channel.port1.onmessage = (ev) => portMsgs.push(ev.data);
      channel.port1.start();

      window.dispatchEvent(
        new MessageEvent('message', {
          source: window.parent,
          data: { type: 'sst:bridge:init', protocolVersion: BRIDGE_PROTOCOL_VERSION, theme: 'dark' },
          ports: [channel.port2],
        })
      );

      // Unchanged window resize event must NOT bypass the threshold (or pass Event as truthy force)
      window.dispatchEvent(new Event('resize'));

      channel.port1.postMessage({
        type: 'sst:bridge:navigate_section',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        sectionId: 'sec-2',
      });

      await new Promise((r) => setTimeout(r, 25));
      const tocMsgs = portMsgs.filter((m) => m.type === 'sst:bridge:toc');
      expect(tocMsgs.length).toBe(1);
      expect(tocMsgs[0].sections[1].offsetTop).toBe(420);
      const resizeMsgs = portMsgs.filter((m) => m.type === 'sst:bridge:resize');
      expect(resizeMsgs.length).toBe(1);
      expect(resizeMsgs[0].height).toBe(2400);
      const scrollReq = portMsgs.find((m) => m.type === 'sst:bridge:scroll_request');
      expect(scrollReq).toBeTruthy();
      expect(scrollReq.top).toBe(420);
      channel.port1.close();
    } finally {
      handle.destroy();
      root.remove();
      Object.defineProperty(window, 'parent', { configurable: true, value: originalParent });
      if (originalScrollHeightDesc) {
        Object.defineProperty(document.documentElement, 'scrollHeight', originalScrollHeightDesc);
      } else {
        delete (document.documentElement as unknown as Record<string, unknown>).scrollHeight;
      }
    }
  });
});
