import {
  AnnotationAnchor,
  BRIDGE_PROTOCOL_VERSION,
  HighlightRestoreItem,
  LectureOutlineItem,
  LectureToParentMessage,
  ParentToLectureMessage,
  ReaderSettingsPayload,
  isParentToLectureMessage,
} from './protocol';

export interface LectureBridgeOptions {
  rootSelector?: string;
}

export interface LectureBridgeHandle {
  emitInteraction: (
    componentId: string,
    eventName: string,
    detail?: Record<string, string | number | boolean>
  ) => void;
  refreshOutline: () => void;
  destroy: () => void;
}

export interface RestoreHighlightsResult {
  anchoredIds: string[];
  detachedIds: string[];
}

export interface RestoreHighlightsOptions {
  append?: boolean;
}

const CONTEXT_CHARS = 48;
const MAX_SELECTION_TEXT_CHARS = 4000;
const EXCLUDED_ANCESTOR_SELECTOR =
  '[data-sst-no-annotate], script, style, noscript, svg, math, .katex-mathml, template, [hidden], button, input, textarea, select, option';

function escapeCssIdent(value: string): string {
  if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
    return CSS.escape(value);
  }
  return value.replace(/["\\]/g, '\\$&');
}

function normalizeWs(value: string): string {
  return value.replace(/\s+/g, ' ').trim();
}

export function collectBlockTextNodes(blockEl: HTMLElement): {
  fullText: string;
  segments: { node: Text; start: number; end: number }[];
} {
  const segments: { node: Text; start: number; end: number }[] = [];
  const parts: string[] = [];
  let cursor = 0;

  const walker = document.createTreeWalker(
    blockEl,
    NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT,
    {
      acceptNode(node) {
        if (node.nodeType === Node.ELEMENT_NODE) {
          const el = node as HTMLElement;
          if (typeof el.matches === 'function' && el.matches(EXCLUDED_ANCESTOR_SELECTOR)) {
            return NodeFilter.FILTER_REJECT;
          }
          if (el.tagName === 'BR') {
            return NodeFilter.FILTER_ACCEPT;
          }
          return NodeFilter.FILTER_SKIP;
        }
        const parent = node.parentElement;
        if (!parent || parent.closest(EXCLUDED_ANCESTOR_SELECTOR)) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    }
  );

  let current = walker.nextNode();
  while (current) {
    if (current.nodeType === Node.ELEMENT_NODE && (current as HTMLElement).tagName === 'BR') {
      parts.push('\n');
      cursor += 1;
    } else if (current.nodeType === Node.TEXT_NODE) {
      const textNode = current as Text;
      const text = textNode.nodeValue || '';
      if (text.length > 0) {
        segments.push({ node: textNode, start: cursor, end: cursor + text.length });
        parts.push(text);
        cursor += text.length;
      }
    }
    current = walker.nextNode();
  }

  return {
    fullText: parts.join(''),
    segments,
  };
}

export function resolveBoundaryOffset(
  segments: { node: Text; start: number; end: number }[],
  container: Node,
  offset: number
): number {
  if (segments.length === 0) return 0;

  if (container.nodeType === Node.TEXT_NODE) {
    const exact = segments.find((seg) => seg.node === container);
    if (exact) {
      const clamped = Math.max(0, Math.min(offset, exact.end - exact.start));
      return exact.start + clamped;
    }
  }

  try {
    const boundary = document.createRange();
    const maxOffset =
      container.nodeType === Node.TEXT_NODE
        ? (container.nodeValue?.length ?? 0)
        : container.childNodes.length;
    boundary.setStart(container, Math.max(0, Math.min(offset, maxOffset)));
    boundary.collapse(true);

    const probe = document.createRange();
    for (const seg of segments) {
      probe.setStart(seg.node, 0);
      probe.collapse(true);
      if (boundary.compareBoundaryPoints(Range.START_TO_START, probe) <= 0) {
        return seg.start;
      }
      const len = seg.end - seg.start;
      probe.setStart(seg.node, len);
      probe.collapse(true);
      if (boundary.compareBoundaryPoints(Range.START_TO_START, probe) <= 0) {
        return seg.end;
      }
    }
  } catch {
    return 0;
  }

  return segments[segments.length - 1].end;
}

export function computeSelectionAnchor(
  rootEl: HTMLElement,
  blockEl: HTMLElement,
  sectionEl: HTMLElement,
  range: Range
): AnnotationAnchor | null {
  if (
    !rootEl.contains(blockEl) ||
    !blockEl.contains(range.startContainer) ||
    !blockEl.contains(range.endContainer) ||
    range.collapsed
  ) {
    return null;
  }

  const sectionId = (sectionEl.getAttribute('data-sst-section-id') || '').trim();
  const blockId = (blockEl.getAttribute('data-sst-block-id') || '').trim();
  if (!sectionId || !blockId) {
    return null;
  }

  const { fullText, segments } = collectBlockTextNodes(blockEl);
  if (!fullText || segments.length === 0) {
    return null;
  }

  const rawStart = resolveBoundaryOffset(segments, range.startContainer, range.startOffset);
  const rawEnd = resolveBoundaryOffset(segments, range.endContainer, range.endOffset);
  const lo = Math.min(rawStart, rawEnd);
  const hi = Math.max(rawStart, rawEnd);
  if (hi <= lo) {
    return null;
  }

  const rawSlice = fullText.slice(lo, hi);
  const leadingWs = rawSlice.length - rawSlice.trimStart().length;
  const trailingWs = rawSlice.length - rawSlice.trimEnd().length;
  const startOffset = lo + leadingWs;
  const endOffset = Math.max(startOffset, hi - trailingWs);
  const selectedText = fullText.slice(startOffset, endOffset);
  if (!selectedText || selectedText.length > MAX_SELECTION_TEXT_CHARS) {
    return null;
  }

  const prefix = fullText.slice(Math.max(0, startOffset - CONTEXT_CHARS), startOffset);
  const suffix = fullText.slice(endOffset, endOffset + CONTEXT_CHARS);

  return {
    sectionId,
    blockId,
    selectedText,
    prefix,
    suffix,
    startOffset,
    endOffset,
  };
}

function unwrapExistingHighlights(root: HTMLElement): void {
  const marks = root.querySelectorAll('mark.sst-highlight[data-sst-annotation-id]');
  marks.forEach((mark) => {
    const parent = mark.parentNode;
    if (!parent) return;
    while (mark.firstChild) {
      parent.insertBefore(mark.firstChild, mark);
    }
    parent.removeChild(mark);
    parent.normalize();
  });
}

function findUnambiguousMatch(
  fullText: string,
  item: HighlightRestoreItem
): { start: number; end: number } | null {
  const target = item.selectedText;
  if (!target) return null;

  const occurrences: number[] = [];
  let searchFrom = 0;
  while (searchFrom <= fullText.length) {
    const idx = fullText.indexOf(target, searchFrom);
    if (idx === -1) break;
    occurrences.push(idx);
    searchFrom = idx + 1;
  }

  if (occurrences.length === 0) {
    return null;
  }

  if (occurrences.length === 1) {
    const idx = occurrences[0];
    // Verify exact partial context first, then normalized-whitespace context if HTML indentation changed
    const actualPrefix = fullText.slice(Math.max(0, idx - CONTEXT_CHARS), idx);
    const actualSuffix = fullText.slice(idx + target.length, idx + target.length + CONTEXT_CHARS);
    const prefixOk =
      !item.prefix ||
      actualPrefix.endsWith(item.prefix.slice(-16)) ||
      (normalizeWs(item.prefix).length > 0 &&
        normalizeWs(actualPrefix).endsWith(normalizeWs(item.prefix).slice(-16)));
    const suffixOk =
      !item.suffix ||
      actualSuffix.startsWith(item.suffix.slice(0, 16)) ||
      (normalizeWs(item.suffix).length > 0 &&
        normalizeWs(actualSuffix).startsWith(normalizeWs(item.suffix).slice(0, 16)));
    if (!prefixOk || !suffixOk) {
      return null;
    }
    return { start: idx, end: idx + target.length };
  }

  // Multiple occurrences: score by prefix + suffix exact or normalized-whitespace overlap
  const scored = occurrences.map((idx) => {
    const actualPrefix = fullText.slice(Math.max(0, idx - CONTEXT_CHARS), idx);
    const actualSuffix = fullText.slice(idx + target.length, idx + target.length + CONTEXT_CHARS);
    let score = 0;
    const prefixExact = Boolean(
      item.prefix && actualPrefix.endsWith(item.prefix.slice(-Math.min(24, item.prefix.length)))
    );
    const normItemPrefix = item.prefix ? normalizeWs(item.prefix) : '';
    const prefixNormalized = Boolean(
      normItemPrefix.length > 0 &&
        normalizeWs(actualPrefix).endsWith(normItemPrefix.slice(-24))
    );
    if (prefixExact || prefixNormalized) {
      score += 2;
    }
    const suffixExact = Boolean(
      item.suffix && actualSuffix.startsWith(item.suffix.slice(0, Math.min(24, item.suffix.length)))
    );
    const normItemSuffix = item.suffix ? normalizeWs(item.suffix) : '';
    const suffixNormalized = Boolean(
      normItemSuffix.length > 0 &&
        normalizeWs(actualSuffix).startsWith(normItemSuffix.slice(0, 24))
    );
    if (suffixExact || suffixNormalized) {
      score += 2;
    }
    if (typeof item.startOffset === 'number' && idx === item.startOffset) {
      score += 1;
    }
    return { idx, score };
  });

  scored.sort((a, b) => b.score - a.score);
  if (scored[0].score === 0) {
    // Ambiguous with zero disambiguating context -> do not guess
    return null;
  }
  if (scored.length > 1 && scored[0].score === scored[1].score) {
    // Still tied between two identical matches -> mark detached
    return null;
  }

  return { start: scored[0].idx, end: scored[0].idx + target.length };
}

interface MarkHighlightMeta {
  color: HighlightRestoreItem['color'];
  hasNote?: boolean;
  label: string;
}

function getMarkAnnotationIds(mark: HTMLElement): string[] {
  const overlapAttr = mark.getAttribute('data-sst-overlapping-ids');
  const raw = overlapAttr ? overlapAttr.split(',') : [mark.getAttribute('data-sst-annotation-id') || ''];
  const out: string[] = [];
  for (const id of raw) {
    const clean = id.trim();
    if (clean && !out.includes(clean)) {
      out.push(clean);
    }
  }
  return out;
}

function getMarkMetaMap(mark: HTMLElement): Record<string, MarkHighlightMeta> {
  const rawJson = mark.getAttribute('data-sst-overlap-meta');
  if (rawJson) {
    try {
      const parsed = JSON.parse(rawJson);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Record<string, MarkHighlightMeta>;
      }
    } catch {
      // ignore malformed attribute
    }
  }
  const primaryId = mark.getAttribute('data-sst-annotation-id');
  const color = (mark.getAttribute('data-sst-hl-color') || 'yellow') as HighlightRestoreItem['color'];
  if (!primaryId) return {};
  return {
    [primaryId]: {
      color,
      hasNote: mark.getAttribute('data-sst-has-note') === 'true',
      label: mark.getAttribute('aria-label') || `Highlighted text`,
    },
  };
}

function applyMarkMetadata(
  mark: HTMLElement,
  primaryId: string,
  allIds: string[],
  metaMap: Record<string, MarkHighlightMeta>
): void {
  const activeMeta = metaMap[primaryId] || { color: 'yellow' as const, label: 'Highlighted text' };
  mark.setAttribute('data-sst-annotation-id', primaryId);
  mark.setAttribute('data-sst-hl-color', activeMeta.color);
  if (activeMeta.hasNote) {
    mark.setAttribute('data-sst-has-note', 'true');
  } else {
    mark.removeAttribute('data-sst-has-note');
  }
  mark.setAttribute('aria-label', activeMeta.label);
  if (allIds.length > 1) {
    mark.setAttribute('data-sst-overlapping-ids', allIds.join(','));
    mark.setAttribute('data-sst-overlap-meta', JSON.stringify(metaMap));
  } else {
    mark.removeAttribute('data-sst-overlapping-ids');
    mark.removeAttribute('data-sst-overlap-meta');
  }
}

function unwrapMarkElement(mark: HTMLElement): void {
  const parent = mark.parentNode;
  if (!parent) return;
  while (mark.firstChild) {
    parent.insertBefore(mark.firstChild, mark);
  }
  parent.removeChild(mark);
  parent.normalize();
}

function removeAnnotationFromMarks(root: HTMLElement, annotationId: string): void {
  const marks = Array.from(root.querySelectorAll<HTMLElement>('mark.sst-highlight[data-sst-annotation-id]'));
  for (const mark of marks) {
    const ids = getMarkAnnotationIds(mark);
    if (!ids.includes(annotationId)) continue;
    const remaining = ids.filter((id) => id !== annotationId);
    if (remaining.length === 0) {
      unwrapMarkElement(mark);
      continue;
    }
    const metaMap = getMarkMetaMap(mark);
    delete metaMap[annotationId];
    const nextPrimary = remaining[remaining.length - 1];
    applyMarkMetadata(mark, nextPrimary, remaining, metaMap);
  }
}

function wrapRangeWithMark(
  segments: { node: Text; start: number; end: number }[],
  matchStart: number,
  matchEnd: number,
  item: HighlightRestoreItem
): void {
  const previewText = item.selectedText.slice(0, 80);
  const label = item.hasNote
    ? `Highlighted text with note: ${previewText}`
    : `Highlighted text: ${previewText}`;

  for (const seg of segments) {
    if (seg.end <= matchStart || seg.start >= matchEnd) {
      continue;
    }
    const localStart = Math.max(0, matchStart - seg.start);
    const localEnd = Math.min(seg.node.length, matchEnd - seg.start);
    if (localEnd <= localStart) continue;

    let targetNode = seg.node;
    if (localStart > 0) {
      targetNode = targetNode.splitText(localStart);
    }
    if (localEnd - localStart < targetNode.length) {
      targetNode.splitText(localEnd - localStart);
    }

    const existingMark = targetNode.parentElement?.closest<HTMLElement>('mark.sst-highlight');
    if (existingMark && existingMark.contains(targetNode)) {
      const parent = existingMark.parentNode;
      if (parent) {
        const beforeNodes: Node[] = [];
        let cursorNode = existingMark.firstChild;
        while (cursorNode && cursorNode !== targetNode) {
          beforeNodes.push(cursorNode);
          cursorNode = cursorNode.nextSibling;
        }
        if (beforeNodes.length > 0) {
          const beforeMark = existingMark.cloneNode(false) as HTMLElement;
          beforeNodes.forEach((n) => beforeMark.appendChild(n));
          parent.insertBefore(beforeMark, existingMark);
        }

        const afterNodes: Node[] = [];
        cursorNode = targetNode.nextSibling;
        while (cursorNode) {
          afterNodes.push(cursorNode);
          cursorNode = cursorNode.nextSibling;
        }
        if (afterNodes.length > 0) {
          const afterMark = existingMark.cloneNode(false) as HTMLElement;
          afterNodes.forEach((n) => afterMark.appendChild(n));
          parent.insertBefore(afterMark, existingMark.nextSibling);
        }
      }

      const ids = getMarkAnnotationIds(existingMark);
      if (!ids.includes(item.annotationId)) {
        ids.push(item.annotationId);
      }
      const metaMap = getMarkMetaMap(existingMark);
      metaMap[item.annotationId] = {
        color: item.color,
        hasNote: Boolean(item.hasNote),
        label,
      };
      applyMarkMetadata(existingMark, item.annotationId, ids, metaMap);
      continue;
    }

    const mark = document.createElement('mark');
    mark.className = 'sst-highlight';
    mark.tabIndex = 0;
    mark.setAttribute('role', 'button');
    applyMarkMetadata(mark, item.annotationId, [item.annotationId], {
      [item.annotationId]: {
        color: item.color,
        hasNote: Boolean(item.hasNote),
        label,
      },
    });
    targetNode.parentNode?.insertBefore(mark, targetNode);
    mark.appendChild(targetNode);
  }
}

export function restoreHighlightsInRoot(
  root: HTMLElement,
  items: HighlightRestoreItem[],
  options: RestoreHighlightsOptions = {}
): RestoreHighlightsResult {
  if (!options.append) {
    unwrapExistingHighlights(root);
  }

  const anchoredIds: string[] = [];
  const detachedIds: string[] = [];

  for (const item of items) {
    if (options.append) {
      removeAnnotationFromMarks(root, item.annotationId);
    }

    const blockEl = root.querySelector<HTMLElement>(
      `[data-sst-block-id="${escapeCssIdent(item.blockId)}"]`
    );
    if (!blockEl || blockEl.closest('[data-sst-no-annotate]')) {
      detachedIds.push(item.annotationId);
      continue;
    }

    const { fullText, segments } = collectBlockTextNodes(blockEl);
    const match = findUnambiguousMatch(fullText, item);
    if (!match) {
      detachedIds.push(item.annotationId);
      continue;
    }

    wrapRangeWithMark(segments, match.start, match.end, item);
    anchoredIds.push(item.annotationId);
  }

  return { anchoredIds, detachedIds };
}

function extractOutline(root: HTMLElement): LectureOutlineItem[] {
  const sections = Array.from(root.querySelectorAll<HTMLElement>('[data-sst-section-id]'));
  const scrollY = typeof window !== 'undefined' ? window.scrollY || 0 : 0;
  return sections
    .map((sec) => {
      const sectionId = sec.getAttribute('data-sst-section-id') || '';
      const heading = sec.querySelector('h1, h2, h3, h4');
      const title = (heading?.textContent || sectionId).trim();
      const level = heading ? Number(heading.tagName.slice(1)) || 2 : 2;
      const rectTop = typeof sec.getBoundingClientRect === 'function' ? sec.getBoundingClientRect().top : 0;
      const rawTop = rectTop + scrollY;
      const offsetTop = rawTop > 0 ? Math.round(rawTop) : Math.max(0, Math.round(sec.offsetTop || 0));
      return { sectionId, title, level, offsetTop };
    })
    .filter((item) => Boolean(item.sectionId));
}

function getElementDocTop(el: HTMLElement): number {
  const scrollY = typeof window !== 'undefined' ? window.scrollY || 0 : 0;
  const rectTop = typeof el.getBoundingClientRect === 'function' ? el.getBoundingClientRect().top : 0;
  const rawTop = rectTop + scrollY;
  return rawTop > 0 ? Math.round(rawTop) : Math.max(0, Math.round(el.offsetTop || 0));
}

function findMarkByAnnotationId(root: HTMLElement, annotationId: string): HTMLElement | null {
  const escapedAnn = escapeCssIdent(annotationId);
  const direct = root.querySelector<HTMLElement>(
    `mark.sst-highlight[data-sst-annotation-id="${escapedAnn}"]`
  );
  if (direct) return direct;
  const shared = Array.from(
    root.querySelectorAll<HTMLElement>('mark.sst-highlight[data-sst-overlapping-ids]')
  );
  return (
    shared.find((m) =>
      (m.getAttribute('data-sst-overlapping-ids') || '')
        .split(',')
        .map((s) => s.trim())
        .includes(annotationId)
    ) || null
  );
}

function applyThemeToDocument(theme: 'light' | 'dark'): void {
  const root = document.documentElement;
  root.setAttribute('data-theme', theme);
  root.classList.remove('light', 'dark');
  root.classList.add(theme);
}

export function initLectureBridge(options: LectureBridgeOptions = {}): LectureBridgeHandle {
  const rootSelector = options.rootSelector || '[data-sst-lecture-root]';
  const rootEl = document.querySelector<HTMLElement>(rootSelector);

  let port: MessagePort | null = null;
  let observer: IntersectionObserver | null = null;
  let lastReportedSection = '';
  let reducedMotionSetting = false;

  const applyReaderSettings = (settings?: ReaderSettingsPayload) => {
    if (!settings) return;
    const docEl = document.documentElement;
    if (settings.fontScale) {
      docEl.setAttribute('data-font-scale', settings.fontScale);
    }
    if (typeof settings.reducedMotion === 'boolean') {
      reducedMotionSetting = settings.reducedMotion;
      docEl.setAttribute('data-reduced-motion', String(settings.reducedMotion));
    }
  };

  const prefersReducedMotion = (): boolean =>
    reducedMotionSetting ||
    document.documentElement.getAttribute('data-reduced-motion') === 'true' ||
    Boolean(
      typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );

  const send = (msg: LectureToParentMessage) => {
    if (port) {
      port.postMessage(msg);
    } else if (window.parent && window.parent !== window) {
      window.parent.postMessage(msg, '*');
    }
  };

  let lastSentOutlineJson = '';

  const sendOutline = (force = false) => {
    if (!rootEl) return;
    const sections = extractOutline(rootEl);
    const serialized = JSON.stringify(sections);
    if (!force && serialized === lastSentOutlineJson) {
      return;
    }
    lastSentOutlineJson = serialized;
    send({
      type: 'sst:bridge:toc',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      sections,
    });
  };

  let lastReportedHeight = 0;

  const sendHeight = (force = false) => {
    const height = Math.ceil(
      Math.max(document.documentElement.scrollHeight, document.body?.scrollHeight || 0)
    );
    if (height > 0 && (force || Math.abs(height - lastReportedHeight) >= 2)) {
      lastReportedHeight = height;
      send({
        type: 'sst:bridge:resize',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        height,
      });
      sendOutline(false);
    }
  };

  const onWindowResize = () => sendHeight();

  const handleParentMessage = (raw: unknown) => {
    if (!isParentToLectureMessage(raw)) return;
    const msg = raw;

    switch (msg.type) {
      case 'sst:bridge:init':
        applyThemeToDocument(msg.theme);
        applyReaderSettings(msg.settings);
        sendOutline(true);
        sendHeight(true);
        break;
      case 'sst:bridge:set_theme':
        applyThemeToDocument(msg.theme);
        sendHeight();
        break;
      case 'sst:bridge:request_outline':
        sendOutline(true);
        break;
      case 'sst:bridge:navigate_section': {
        if (!rootEl) break;
        const escapedSec = escapeCssIdent(msg.sectionId);
        const sec = rootEl.querySelector<HTMLElement>(
          `[data-sst-section-id="${escapedSec}"]`
        );
        if (sec) {
          const behavior = prefersReducedMotion() ? 'auto' : 'smooth';
          send({
            type: 'sst:bridge:scroll_request',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            top: getElementDocTop(sec),
            behavior,
          });
          if (typeof sec.scrollIntoView === 'function') {
            sec.scrollIntoView({ behavior, block: 'start' });
          }
        }
        break;
      }
      case 'sst:bridge:jump_annotation': {
        if (!rootEl) break;
        const mark = findMarkByAnnotationId(rootEl, msg.annotationId);
        if (mark) {
          const behavior = prefersReducedMotion() ? 'auto' : 'smooth';
          send({
            type: 'sst:bridge:scroll_request',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            top: getElementDocTop(mark),
            behavior,
          });
          if (typeof mark.scrollIntoView === 'function') {
            mark.scrollIntoView({ behavior, block: 'center' });
          }
          mark.classList.add('sst-highlight-flash');
          window.setTimeout(() => mark.classList.remove('sst-highlight-flash'), 1200);
        }
        break;
      }
      case 'sst:bridge:restore_highlights': {
        if (!rootEl) break;
        const res = restoreHighlightsInRoot(rootEl, msg.highlights, {
          append: Boolean(msg.append),
        });
        send({
          type: 'sst:bridge:highlights_restored',
          protocolVersion: BRIDGE_PROTOCOL_VERSION,
          anchoredIds: res.anchoredIds,
          detachedIds: res.detachedIds,
        });
        break;
      }
      case 'sst:bridge:set_reader_settings': {
        applyReaderSettings(msg.settings);
        sendHeight();
        break;
      }
      default:
        break;
    }
  };

  const onWindowMessage = (event: MessageEvent) => {
    if (event.source !== window.parent) return;
    if (!isParentToLectureMessage(event.data)) return;
    if (event.data.type === 'sst:bridge:init' && event.ports && event.ports[0]) {
      if (port) {
        port.onmessage = null;
        port.close();
      }
      port = event.ports[0];
      port.onmessage = (portEvent) => handleParentMessage(portEvent.data);
      port.start();
      handleParentMessage(event.data);
    }
  };

  const onSelectionUp = () => {
    if (!rootEl) return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return;

    const range = sel.getRangeAt(0);
    const asEl = (n: Node | null): HTMLElement | null =>
      !n ? null : n.nodeType === Node.ELEMENT_NODE ? (n as HTMLElement) : n.parentElement;
    const commonEl = asEl(range.commonAncestorContainer);
    const startEl = asEl(range.startContainer);
    const endEl = asEl(range.endContainer);

    if (
      !commonEl ||
      !startEl ||
      !endEl ||
      commonEl.closest(EXCLUDED_ANCESTOR_SELECTOR) ||
      startEl.closest(EXCLUDED_ANCESTOR_SELECTOR) ||
      endEl.closest(EXCLUDED_ANCESTOR_SELECTOR)
    ) {
      return;
    }

    const blockEl = commonEl.closest<HTMLElement>('[data-sst-block-id]');
    const sectionEl = commonEl.closest<HTMLElement>('[data-sst-section-id]');
    if (!blockEl || !sectionEl || !rootEl.contains(blockEl)) {
      return;
    }
    const excludedChildren = blockEl.querySelectorAll('[data-sst-no-annotate], button, input, textarea, select');
    for (const child of Array.from(excludedChildren)) {
      if (typeof range.intersectsNode === 'function' && range.intersectsNode(child)) {
        return;
      }
    }

    const anchor = computeSelectionAnchor(rootEl, blockEl, sectionEl, range);
    if (!anchor) {
      return;
    }

    const rect = range.getBoundingClientRect();
    send({
      type: 'sst:bridge:selection',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      anchor,
      rect: {
        top: rect.top,
        left: rect.left,
        width: rect.width,
        height: rect.height,
      },
    });
  };

  const emitHighlightClick = (mark: HTMLElement) => {
    const annotationId = mark.getAttribute('data-sst-annotation-id');
    if (!annotationId) return;
    const rect = mark.getBoundingClientRect();
    send({
      type: 'sst:bridge:highlight_click',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      annotationId,
      rect: {
        top: rect.top,
        left: rect.left,
        width: rect.width,
        height: rect.height,
      },
    });
  };

  const onRootClick = (event: MouseEvent) => {
    const target = event.target as HTMLElement | null;
    const mark = target?.closest<HTMLElement>('mark.sst-highlight[data-sst-annotation-id]');
    if (!mark) return;
    emitHighlightClick(mark);
  };

  const onRootKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const target = event.target as HTMLElement | null;
    const mark = target?.closest<HTMLElement>('mark.sst-highlight[data-sst-annotation-id]');
    if (!mark) return;
    event.preventDefault();
    emitHighlightClick(mark);
  };

  let activeHoverMark: HTMLElement | null = null;

  const onRootMouseOver = (event: MouseEvent) => {
    const target = event.target as HTMLElement | null;
    const mark = target?.closest<HTMLElement>('mark.sst-highlight[data-sst-annotation-id]') || null;
    if (!mark || mark === activeHoverMark) return;
    activeHoverMark = mark;
    const annotationId = mark.getAttribute('data-sst-annotation-id');
    if (!annotationId) return;
    const rect = mark.getBoundingClientRect();
    send({
      type: 'sst:bridge:highlight_hover',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      annotationId,
      rect: {
        top: rect.top,
        left: rect.left,
        width: rect.width,
        height: rect.height,
      },
    });
  };

  const onRootMouseOut = (event: MouseEvent) => {
    if (!activeHoverMark) return;
    const related = event.relatedTarget as HTMLElement | null;
    if (related && activeHoverMark.contains(related)) {
      return;
    }
    const annotationId = activeHoverMark.getAttribute('data-sst-annotation-id');
    activeHoverMark = null;
    if (!annotationId) return;
    send({
      type: 'sst:bridge:highlight_hover_end',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      annotationId,
    });
  };

  let resizeObserver: ResizeObserver | null = null;
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => sendHeight());
    resizeObserver.observe(document.documentElement);
    if (document.body) {
      resizeObserver.observe(document.body);
    }
  }

  window.addEventListener('message', onWindowMessage);
  window.addEventListener('resize', onWindowResize);
  document.addEventListener('mouseup', onSelectionUp);
  document.addEventListener('touchend', onSelectionUp);
  rootEl?.addEventListener('click', onRootClick);
  rootEl?.addEventListener('keydown', onRootKeyDown);
  rootEl?.addEventListener('mouseover', onRootMouseOver);
  rootEl?.addEventListener('mouseout', onRootMouseOut);

  if (rootEl && typeof IntersectionObserver !== 'undefined') {
    observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((e) => e.isIntersecting);
        if (visible.length === 0) return;
        visible.sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        const secId = visible[0].target.getAttribute('data-sst-section-id') || '';
        if (secId && secId !== lastReportedSection) {
          lastReportedSection = secId;
          const maxScroll = Math.max(
            1,
            document.documentElement.scrollHeight - window.innerHeight
          );
          send({
            type: 'sst:bridge:reading_position',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            sectionId: secId,
            scrollRatio: Math.min(1, Math.max(0, window.scrollY / maxScroll)),
          });
        }
      },
      { rootMargin: '-10% 0px -65% 0px', threshold: [0, 0.25] }
    );
    rootEl.querySelectorAll('[data-sst-section-id]').forEach((el) => observer?.observe(el));
  }

  // Announce readiness to parent shell; outline and height are sent after MessagePort init
  send({
    type: 'sst:bridge:ready',
    protocolVersion: BRIDGE_PROTOCOL_VERSION,
  });

  return {
    emitInteraction(componentId, eventName, detail) {
      send({
        type: 'sst:bridge:interaction',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        componentId,
        eventName,
        detail,
      });
    },
    refreshOutline() {
      sendOutline();
    },
    destroy() {
      window.removeEventListener('message', onWindowMessage);
      window.removeEventListener('resize', onWindowResize);
      document.removeEventListener('mouseup', onSelectionUp);
      document.removeEventListener('touchend', onSelectionUp);
      rootEl?.removeEventListener('click', onRootClick);
      rootEl?.removeEventListener('keydown', onRootKeyDown);
      rootEl?.removeEventListener('mouseover', onRootMouseOver);
      rootEl?.removeEventListener('mouseout', onRootMouseOut);
      observer?.disconnect();
      resizeObserver?.disconnect();
      port?.close();
      port = null;
    },
  };
}
