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
  'sst:bridge:init',
  'sst:bridge:restore_highlights',
  'sst:bridge:navigate_section',
  'sst:bridge:jump_annotation',
  'sst:bridge:request_outline',
  'sst:bridge:set_theme',
  'sst:bridge:set_reader_settings',
]);

export function isValidBridgeMessage(msg: unknown): msg is BridgeMessage {
  if (!msg || typeof msg !== 'object' || Array.isArray(msg)) {
    return false;
  }
  const candidate = msg as Record<string, unknown>;
  if (candidate.protocolVersion !== BRIDGE_PROTOCOL_VERSION) {
    return false;
  }
  if (typeof candidate.type !== 'string' || !ALLOWED_BRIDGE_TYPES.has(candidate.type)) {
    return false;
  }
  try {
    const serialized = JSON.stringify(candidate);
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
