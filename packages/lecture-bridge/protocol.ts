export const BRIDGE_PROTOCOL_VERSION = 1 as const;
export const MAX_BRIDGE_PAYLOAD_BYTES = 32_768;

export type HighlightColor = 'yellow' | 'blue' | 'green' | 'pink';

export interface BridgeRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

export interface LectureOutlineItem {
  sectionId: string;
  title: string;
  level: number;
  offsetTop?: number;
}

export interface AnnotationAnchor {
  sectionId: string;
  blockId: string;
  selectedText: string;
  prefix: string;
  suffix: string;
  startOffset: number;
  endOffset: number;
}

export interface HighlightRestoreItem extends AnnotationAnchor {
  annotationId: string;
  color: HighlightColor;
  hasNote?: boolean;
}

export interface ReaderSettingsPayload {
  fontScale?: 'normal' | 'large';
  reducedMotion?: boolean;
}

// Lecture -> Parent messages
export type LectureToParentMessage =
  | {
      type: 'sst:bridge:ready';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
    }
  | {
      type: 'sst:bridge:toc';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      sections: LectureOutlineItem[];
    }
  | {
      type: 'sst:bridge:selection';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      anchor: AnnotationAnchor;
      rect: BridgeRect;
    }
  | {
      type: 'sst:bridge:highlight_click';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      annotationId: string;
      rect: BridgeRect;
    }
  | {
      type: 'sst:bridge:highlight_hover';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      annotationId: string;
      rect: BridgeRect;
    }
  | {
      type: 'sst:bridge:highlight_hover_end';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      annotationId: string;
    }
  | {
      type: 'sst:bridge:reading_position';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      sectionId: string;
      scrollRatio: number;
    }
  | {
      type: 'sst:bridge:interaction';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      componentId: string;
      eventName: string;
      detail?: Record<string, string | number | boolean>;
    }
  | {
      type: 'sst:bridge:highlights_restored';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      anchoredIds: string[];
      detachedIds: string[];
    }
  | {
      type: 'sst:bridge:error';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      code: string;
      message: string;
    }
  | {
      type: 'sst:bridge:resize';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      height: number;
    }
  | {
      type: 'sst:bridge:scroll_request';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      top: number;
      behavior?: 'smooth' | 'auto';
    };

// Parent -> Lecture messages
export type ParentToLectureMessage =
  | {
      type: 'sst:bridge:init';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      theme: 'light' | 'dark';
      settings?: ReaderSettingsPayload;
    }
  | {
      type: 'sst:bridge:restore_highlights';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      highlights: HighlightRestoreItem[];
      append?: boolean;
    }
  | {
      type: 'sst:bridge:navigate_section';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      sectionId: string;
    }
  | {
      type: 'sst:bridge:jump_annotation';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      annotationId: string;
    }
  | {
      type: 'sst:bridge:request_outline';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
    }
  | {
      type: 'sst:bridge:set_theme';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      theme: 'light' | 'dark';
    }
  | {
      type: 'sst:bridge:set_reader_settings';
      protocolVersion: typeof BRIDGE_PROTOCOL_VERSION;
      settings: ReaderSettingsPayload;
    };

export type BridgeMessage = LectureToParentMessage | ParentToLectureMessage;

const ALLOWED_BRIDGE_TYPES = new Set<string>([
  'sst:bridge:ready',
  'sst:bridge:toc',
  'sst:bridge:selection',
  'sst:bridge:highlight_click',
  'sst:bridge:highlight_hover',
  'sst:bridge:highlight_hover_end',
  'sst:bridge:reading_position',
  'sst:bridge:interaction',
  'sst:bridge:highlights_restored',
  'sst:bridge:error',
  'sst:bridge:resize',
  'sst:bridge:scroll_request',
  'sst:bridge:init',
  'sst:bridge:restore_highlights',
  'sst:bridge:navigate_section',
  'sst:bridge:jump_annotation',
  'sst:bridge:request_outline',
  'sst:bridge:set_theme',
  'sst:bridge:set_reader_settings',
]);

const MAX_TOC_ITEMS = 500;
const MAX_RESTORE_HIGHLIGHTS = 1000;
const MAX_ID_LIST_ITEMS = 1000;
const MAX_RESIZE_HEIGHT = 200_000;

function isPlainObject(val: unknown): val is Record<string, unknown> {
  return Boolean(val) && typeof val === 'object' && !Array.isArray(val);
}

function isFiniteNumber(val: unknown): val is number {
  return typeof val === 'number' && Number.isFinite(val);
}

function isNonNegativeInt(val: unknown): val is number {
  return typeof val === 'number' && Number.isInteger(val) && val >= 0;
}

function isNonEmptyString(val: unknown, maxLen = 512): val is string {
  return typeof val === 'string' && val.length > 0 && val.length <= maxLen;
}

function isHighlightColor(val: unknown): val is HighlightColor {
  return val === 'yellow' || val === 'blue' || val === 'green' || val === 'pink';
}

function isTheme(val: unknown): val is 'light' | 'dark' {
  return val === 'light' || val === 'dark';
}

function isBridgeRect(val: unknown): val is BridgeRect {
  return (
    isPlainObject(val) &&
    isFiniteNumber(val.top) &&
    isFiniteNumber(val.left) &&
    isFiniteNumber(val.width) &&
    val.width >= 0 &&
    isFiniteNumber(val.height) &&
    val.height >= 0
  );
}

function isLectureOutlineItem(val: unknown): val is LectureOutlineItem {
  return (
    isPlainObject(val) &&
    isNonEmptyString(val.sectionId, 160) &&
    typeof val.title === 'string' &&
    val.title.length <= 400 &&
    isFiniteNumber(val.level) &&
    val.level >= 1 &&
    val.level <= 6 &&
    (val.offsetTop === undefined ||
      (isFiniteNumber(val.offsetTop) && val.offsetTop >= 0 && val.offsetTop <= MAX_RESIZE_HEIGHT))
  );
}

function isAnnotationAnchor(val: unknown): val is AnnotationAnchor {
  return (
    isPlainObject(val) &&
    isNonEmptyString(val.sectionId, 160) &&
    isNonEmptyString(val.blockId, 160) &&
    isNonEmptyString(val.selectedText, 4000) &&
    typeof val.prefix === 'string' &&
    val.prefix.length <= 240 &&
    typeof val.suffix === 'string' &&
    val.suffix.length <= 240 &&
    isNonNegativeInt(val.startOffset) &&
    isNonNegativeInt(val.endOffset) &&
    val.endOffset >= val.startOffset
  );
}

function isHighlightRestoreItem(val: unknown): val is HighlightRestoreItem {
  if (!isAnnotationAnchor(val)) return false;
  const rec = val as unknown as Record<string, unknown>;
  return (
    isNonEmptyString(rec.annotationId, 160) &&
    isHighlightColor(rec.color) &&
    (rec.hasNote === undefined || typeof rec.hasNote === 'boolean')
  );
}

function isReaderSettingsPayload(val: unknown): val is ReaderSettingsPayload {
  if (!isPlainObject(val)) return false;
  if (val.fontScale !== undefined && val.fontScale !== 'normal' && val.fontScale !== 'large') {
    return false;
  }
  if (val.reducedMotion !== undefined && typeof val.reducedMotion !== 'boolean') {
    return false;
  }
  return true;
}

function isInteractionDetail(val: unknown): val is Record<string, string | number | boolean> {
  if (!isPlainObject(val)) return false;
  const entries = Object.entries(val);
  if (entries.length > 32) return false;
  return entries.every(
    ([, v]) =>
      typeof v === 'string' || typeof v === 'boolean' || isFiniteNumber(v)
  );
}

function hasValidEnvelopeAndSize(msg: unknown): msg is Record<string, unknown> {
  if (!isPlainObject(msg)) {
    return false;
  }
  if (msg.protocolVersion !== BRIDGE_PROTOCOL_VERSION) {
    return false;
  }
  if (typeof msg.type !== 'string' || !ALLOWED_BRIDGE_TYPES.has(msg.type)) {
    return false;
  }
  try {
    const serialized = JSON.stringify(msg);
    if (typeof serialized !== 'string') return false;
    const byteLength =
      typeof TextEncoder !== 'undefined'
        ? new TextEncoder().encode(serialized).length
        : serialized.length;
    if (byteLength > MAX_BRIDGE_PAYLOAD_BYTES) {
      return false;
    }
  } catch {
    return false;
  }
  return true;
}

export function isLectureToParentMessage(msg: unknown): msg is LectureToParentMessage {
  if (!hasValidEnvelopeAndSize(msg)) return false;
  switch (msg.type) {
    case 'sst:bridge:ready':
      return true;
    case 'sst:bridge:toc':
      return (
        Array.isArray(msg.sections) &&
        msg.sections.length <= MAX_TOC_ITEMS &&
        msg.sections.every(isLectureOutlineItem)
      );
    case 'sst:bridge:selection':
      return isAnnotationAnchor(msg.anchor) && isBridgeRect(msg.rect);
    case 'sst:bridge:highlight_click':
    case 'sst:bridge:highlight_hover':
      return isNonEmptyString(msg.annotationId, 160) && isBridgeRect(msg.rect);
    case 'sst:bridge:highlight_hover_end':
      return isNonEmptyString(msg.annotationId, 160);
    case 'sst:bridge:reading_position':
      return (
        isNonEmptyString(msg.sectionId, 160) &&
        isFiniteNumber(msg.scrollRatio) &&
        msg.scrollRatio >= 0 &&
        msg.scrollRatio <= 1
      );
    case 'sst:bridge:interaction':
      return (
        isNonEmptyString(msg.componentId, 160) &&
        isNonEmptyString(msg.eventName, 160) &&
        (msg.detail === undefined || isInteractionDetail(msg.detail))
      );
    case 'sst:bridge:highlights_restored':
      return (
        Array.isArray(msg.anchoredIds) &&
        msg.anchoredIds.length <= MAX_ID_LIST_ITEMS &&
        msg.anchoredIds.every((id) => isNonEmptyString(id, 160)) &&
        Array.isArray(msg.detachedIds) &&
        msg.detachedIds.length <= MAX_ID_LIST_ITEMS &&
        msg.detachedIds.every((id) => isNonEmptyString(id, 160))
      );
    case 'sst:bridge:error':
      return isNonEmptyString(msg.code, 120) && typeof msg.message === 'string' && msg.message.length <= 2000;
    case 'sst:bridge:resize':
      return isFiniteNumber(msg.height) && msg.height > 0 && msg.height <= MAX_RESIZE_HEIGHT;
    case 'sst:bridge:scroll_request':
      return (
        isFiniteNumber(msg.top) &&
        msg.top >= 0 &&
        msg.top <= MAX_RESIZE_HEIGHT &&
        (msg.behavior === undefined || msg.behavior === 'smooth' || msg.behavior === 'auto')
      );
    default:
      return false;
  }
}

export function isParentToLectureMessage(msg: unknown): msg is ParentToLectureMessage {
  if (!hasValidEnvelopeAndSize(msg)) return false;
  switch (msg.type) {
    case 'sst:bridge:init':
      return isTheme(msg.theme) && (msg.settings === undefined || isReaderSettingsPayload(msg.settings));
    case 'sst:bridge:restore_highlights':
      return (
        Array.isArray(msg.highlights) &&
        msg.highlights.length <= MAX_RESTORE_HIGHLIGHTS &&
        msg.highlights.every(isHighlightRestoreItem) &&
        (msg.append === undefined || typeof msg.append === 'boolean')
      );
    case 'sst:bridge:navigate_section':
      return isNonEmptyString(msg.sectionId, 160);
    case 'sst:bridge:jump_annotation':
      return isNonEmptyString(msg.annotationId, 160);
    case 'sst:bridge:request_outline':
      return true;
    case 'sst:bridge:set_theme':
      return isTheme(msg.theme);
    case 'sst:bridge:set_reader_settings':
      return isReaderSettingsPayload(msg.settings);
    default:
      return false;
  }
}

export function isValidBridgeMessage(msg: unknown): msg is BridgeMessage {
  return isLectureToParentMessage(msg) || isParentToLectureMessage(msg);
}
