import React, { useEffect, useRef, useState, useCallback, useImperativeHandle } from 'react';
import { api } from '@/services/apiClient';
import { useTheme } from '@/context/ThemeContext';
import {
  AnnotationAnchor,
  BRIDGE_PROTOCOL_VERSION,
  BridgeRect,
  HighlightRestoreItem,
  LectureOutlineItem,
  LectureToParentMessage,
  ParentToLectureMessage,
  isLectureToParentMessage,
} from '@sst/lecture-bridge';
import { AlertTriangle, RotateCcw } from 'lucide-react';
import { Skeleton } from '@/shared/ui';

export interface ContentSessionResponse {
  note_id: string;
  version: number;
  entry_url: string;
  expires_at: string;
  bridge_protocol_version: number;
  content_checksum: string;
}

export interface IsolatedLectureFrameHandle {
  navigateToSection: (sectionId: string) => void;
  jumpToAnnotation: (annotationId: string) => void;
  restoreHighlights: (highlights: HighlightRestoreItem[]) => void;
}

interface IsolatedLectureFrameProps {
  noteId: string;
  title: string;
  version?: number;
  onOutlineChange?: (items: LectureOutlineItem[]) => void;
  onActiveSectionChange?: (sectionId: string) => void;
  onSelection?: (anchor: AnnotationAnchor, rect: BridgeRect) => void;
  onHighlightClick?: (annotationId: string, rect: BridgeRect) => void;
  onHighlightHover?: (annotationId: string, rect: BridgeRect) => void;
  onHighlightHoverEnd?: (annotationId: string) => void;
  onHighlightsRestored?: (anchoredIds: string[], detachedIds: string[]) => void;
}

const HIGHLIGHT_BATCH_MAX_BYTES = 24_000;
const ENVELOPE_OVERHEAD_BYTES = 160;
const READY_TIMEOUT_MS = 15_000;
const RESTORE_ACK_TIMEOUT_MS = 5_000;
const MAX_TIMEOUT_DELAY_MS = 2_000_000_000;

function findScrollContainer(el: HTMLElement | null): HTMLElement | Window {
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

export const IsolatedLectureFrame = React.forwardRef<
  IsolatedLectureFrameHandle,
  IsolatedLectureFrameProps
>(
  (
    {
      noteId,
      title,
      version,
      onOutlineChange,
      onActiveSectionChange,
      onSelection,
      onHighlightClick,
      onHighlightHover,
      onHighlightHoverEnd,
      onHighlightsRestored,
    },
    ref
  ) => {
    const { resolvedTheme } = useTheme();
    const iframeRef = useRef<HTMLIFrameElement | null>(null);
    const portRef = useRef<MessagePort | null>(null);
    const sessionReqIdRef = useRef<number>(0);
    const pendingRestoreBatchesRef = useRef<
      Array<{ remaining: number; anchored: string[]; detached: string[]; timerId?: number }>
    >([]);
    const queuedHighlightsRef = useRef<HighlightRestoreItem[] | null>(null);
    const pendingJumpAnnotationIdRef = useRef<string | null>(null);
    const outlineItemsRef = useRef<LectureOutlineItem[]>([]);
    const lastActiveSectionRef = useRef<string>('');
    const lastLectureKeyRef = useRef<string>(`${noteId}:${version ?? ''}`);
    const themeRef = useRef(resolvedTheme);
    themeRef.current = resolvedTheme;
    const callbacksRef = useRef({
      onOutlineChange,
      onActiveSectionChange,
      onSelection,
      onHighlightClick,
      onHighlightHover,
      onHighlightHoverEnd,
      onHighlightsRestored,
    });
    callbacksRef.current = {
      onOutlineChange,
      onActiveSectionChange,
      onSelection,
      onHighlightClick,
      onHighlightHover,
      onHighlightHoverEnd,
      onHighlightsRestored,
    };

    const [session, setSession] = useState<ContentSessionResponse | null>(null);
    const [loading, setLoading] = useState<boolean>(true);
    const [error, setError] = useState<string | null>(null);
    const [frameReady, setFrameReady] = useState<boolean>(false);
    const [readyTimedOut, setReadyTimedOut] = useState<boolean>(false);
    const [sessionExpired, setSessionExpired] = useState<boolean>(false);
    const [frameHeight, setFrameHeight] = useState<number | null>(null);

    const sendToLecture = useCallback((msg: ParentToLectureMessage) => {
      portRef.current?.postMessage(msg);
    }, []);

    const clearPendingRestoreTimers = useCallback(() => {
      pendingRestoreBatchesRef.current.forEach((entry) => {
        if (entry.timerId !== undefined) {
          window.clearTimeout(entry.timerId);
        }
      });
      pendingRestoreBatchesRef.current = [];
    }, []);

    const flushPendingJump = useCallback(() => {
      const targetId = pendingJumpAnnotationIdRef.current;
      if (
        !targetId ||
        !portRef.current ||
        pendingRestoreBatchesRef.current.length > 0 ||
        queuedHighlightsRef.current !== null
      ) {
        return;
      }
      pendingJumpAnnotationIdRef.current = null;
      sendToLecture({
        type: 'sst:bridge:jump_annotation',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        annotationId: targetId,
      });
    }, [sendToLecture]);

    const dispatchRestoreHighlights = useCallback(
      (highlights: HighlightRestoreItem[]) => {
        if (!portRef.current) {
          queuedHighlightsRef.current = highlights;
          return;
        }
        queuedHighlightsRef.current = null;
        const validHighlights = highlights.filter(
          (item) =>
            Boolean(item?.annotationId) &&
            Boolean(item?.blockId) &&
            Boolean(item?.selectedText) &&
            item.endOffset >= item.startOffset
        );
        const batches = chunkHighlightRestoreBatches(validHighlights, HIGHLIGHT_BATCH_MAX_BYTES);
        if (batches.length === 0) {
          callbacksRef.current.onHighlightsRestored?.([], []);
          flushPendingJump();
          return;
        }
        const entry: {
          remaining: number;
          anchored: string[];
          detached: string[];
          timerId?: number;
        } = {
          remaining: batches.length,
          anchored: [],
          detached: [],
        };
        entry.timerId = window.setTimeout(() => {
          const idx = pendingRestoreBatchesRef.current.indexOf(entry);
          if (idx === -1) return;
          pendingRestoreBatchesRef.current.splice(idx, 1);
          callbacksRef.current.onHighlightsRestored?.(
            Array.from(new Set(entry.anchored)),
            Array.from(new Set(entry.detached))
          );
          flushPendingJump();
        }, RESTORE_ACK_TIMEOUT_MS);
        pendingRestoreBatchesRef.current.push(entry);
        batches.forEach((batch, idx) => {
          sendToLecture({
            type: 'sst:bridge:restore_highlights',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            highlights: batch,
            append: idx > 0,
          });
        });
      },
      [sendToLecture, flushPendingJump]
    );

    useImperativeHandle(
      ref,
      () => ({
        navigateToSection(sectionId: string) {
          sendToLecture({
            type: 'sst:bridge:navigate_section',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            sectionId,
          });
        },
        jumpToAnnotation(annotationId: string) {
          if (
            !portRef.current ||
            pendingRestoreBatchesRef.current.length > 0 ||
            queuedHighlightsRef.current !== null
          ) {
            pendingJumpAnnotationIdRef.current = annotationId;
            return;
          }
          sendToLecture({
            type: 'sst:bridge:jump_annotation',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            annotationId,
          });
        },
        restoreHighlights(highlights: HighlightRestoreItem[]) {
          dispatchRestoreHighlights(highlights);
        },
      }),
      [sendToLecture, dispatchRestoreHighlights]
    );

    const fetchSession = useCallback(async () => {
      const reqId = ++sessionReqIdRef.current;
      const lectureKey = `${noteId}:${version ?? ''}`;
      setLoading(true);
      setSession(null);
      setError(null);
      setReadyTimedOut(false);
      setSessionExpired(false);
      setFrameReady(false);
      setFrameHeight(null);
      clearPendingRestoreTimers();
      queuedHighlightsRef.current = null;
      pendingJumpAnnotationIdRef.current = null;
      outlineItemsRef.current = [];
      lastActiveSectionRef.current = '';
      if (lastLectureKeyRef.current !== lectureKey) {
        lastLectureKeyRef.current = lectureKey;
        callbacksRef.current.onOutlineChange?.([]);
        callbacksRef.current.onActiveSectionChange?.('');
      }
      portRef.current?.close();
      portRef.current = null;

      try {
        const suffix = version ? `?version=${encodeURIComponent(String(version))}` : '';
        const res = await api.post<ContentSessionResponse>(
          `/api/notes/${encodeURIComponent(noteId)}/content-session${suffix}`
        );
        if (reqId !== sessionReqIdRef.current) return;
        setSession(res);
      } catch (err: any) {
        if (reqId !== sessionReqIdRef.current) return;
        setSession(null);
        setError(err?.message || 'Could not authorize isolated lecture session.');
      } finally {
        if (reqId === sessionReqIdRef.current) {
          setLoading(false);
        }
      }
    }, [noteId, version, clearPendingRestoreTimers]);

    useEffect(() => {
      fetchSession();
      return () => {
        sessionReqIdRef.current += 1;
        clearPendingRestoreTimers();
        portRef.current?.close();
        portRef.current = null;
      };
    }, [fetchSession, clearPendingRestoreTimers]);

    // 15s ready-timeout while waiting for sst:bridge:ready
    useEffect(() => {
      if (loading || error || !session || frameReady) {
        return;
      }
      const timer = window.setTimeout(() => {
        setReadyTimedOut(true);
      }, READY_TIMEOUT_MS);
      return () => window.clearTimeout(timer);
    }, [loading, error, session, frameReady]);

    // Detect capability expiration on background tab return AND active foreground reading
    useEffect(() => {
      if (!session?.expires_at) return;
      const expiresMs = Date.parse(session.expires_at);
      if (!Number.isFinite(expiresMs)) return;

      const onVisibilityChange = () => {
        if (document.visibilityState !== 'visible') return;
        if (Date.now() >= expiresMs) {
          setSessionExpired(true);
        }
      };
      document.addEventListener('visibilitychange', onVisibilityChange);

      let expiryTimer: number | undefined;
      const scheduleForegroundExpiry = () => {
        const remaining = expiresMs - Date.now();
        if (remaining <= 0) return;
        const delay = Math.min(MAX_TIMEOUT_DELAY_MS, remaining);
        expiryTimer = window.setTimeout(() => {
          if (Date.now() >= expiresMs) {
            setSessionExpired(true);
          } else {
            scheduleForegroundExpiry();
          }
        }, delay);
      };
      scheduleForegroundExpiry();

      return () => {
        document.removeEventListener('visibilitychange', onVisibilityChange);
        if (expiryTimer !== undefined) {
          window.clearTimeout(expiryTimer);
        }
      };
    }, [session?.expires_at]);

    // Parent viewport TOC scrollspy for cross-origin isolated HTML lectures
    useEffect(() => {
      if (!frameReady) return;
      const updateActiveSectionFromScroll = () => {
        const items = outlineItemsRef.current;
        const iframe = iframeRef.current;
        if (!iframe || items.length === 0) return;
        const rect = iframe.getBoundingClientRect();
        const viewportOffsetIntoFrame = 120 - rect.top;
        let currentId = items[0].sectionId;
        for (const item of items) {
          const itemTop = typeof item.offsetTop === 'number' ? item.offsetTop : 0;
          if (itemTop <= viewportOffsetIntoFrame) {
            currentId = item.sectionId;
          }
        }
        if (currentId && currentId !== lastActiveSectionRef.current) {
          lastActiveSectionRef.current = currentId;
          callbacksRef.current.onActiveSectionChange?.(currentId);
        }
      };

      const container = findScrollContainer(iframeRef.current);
      window.addEventListener('scroll', updateActiveSectionFromScroll, { passive: true });
      if (container !== window) {
        container.addEventListener('scroll', updateActiveSectionFromScroll, { passive: true });
      }
      return () => {
        window.removeEventListener('scroll', updateActiveSectionFromScroll);
        if (container !== window) {
          container.removeEventListener('scroll', updateActiveSectionFromScroll);
        }
      };
    }, [frameReady]);

    useEffect(() => {
      const toViewportRect = (rect: BridgeRect): BridgeRect => {
        const frameRect = iframeRef.current?.getBoundingClientRect();
        if (!frameRect) return rect;
        return {
          top: frameRect.top + rect.top,
          left: frameRect.left + rect.left,
          width: rect.width,
          height: rect.height,
        };
      };

      const scrollToIframeTop = (topWithinIframe: number, behavior: 'smooth' | 'auto' = 'smooth') => {
        const iframe = iframeRef.current;
        if (!iframe) return;
        const iframeRect = iframe.getBoundingClientRect();
        const container = findScrollContainer(iframe);
        const navbarOffset = 88;
        if (container === window) {
          const targetTop = Math.max(0, window.scrollY + iframeRect.top + topWithinIframe - navbarOffset);
          if (typeof window.scrollTo === 'function') {
            window.scrollTo({ top: targetTop, behavior });
          }
        } else {
          const containerRect = (container as HTMLElement).getBoundingClientRect();
          const targetTop = Math.max(
            0,
            (container as HTMLElement).scrollTop + (iframeRect.top - containerRect.top) + topWithinIframe - navbarOffset
          );
          if (typeof (container as HTMLElement).scrollTo === 'function') {
            (container as HTMLElement).scrollTo({ top: targetTop, behavior });
          }
        }
      };

      const handleBridgePayload = (data: unknown) => {
        if (!isLectureToParentMessage(data)) return;
        const msg = data;

        switch (msg.type) {
          case 'sst:bridge:toc':
            outlineItemsRef.current = msg.sections;
            if (msg.sections.length > 0 && !lastActiveSectionRef.current) {
              lastActiveSectionRef.current = msg.sections[0].sectionId;
              callbacksRef.current.onActiveSectionChange?.(msg.sections[0].sectionId);
            }
            callbacksRef.current.onOutlineChange?.(msg.sections);
            break;
          case 'sst:bridge:selection':
            callbacksRef.current.onSelection?.(msg.anchor, toViewportRect(msg.rect));
            break;
          case 'sst:bridge:highlight_click':
            callbacksRef.current.onHighlightClick?.(msg.annotationId, toViewportRect(msg.rect));
            break;
          case 'sst:bridge:highlight_hover':
            callbacksRef.current.onHighlightHover?.(msg.annotationId, toViewportRect(msg.rect));
            break;
          case 'sst:bridge:highlight_hover_end':
            callbacksRef.current.onHighlightHoverEnd?.(msg.annotationId);
            break;
          case 'sst:bridge:scroll_request':
            scrollToIframeTop(msg.top, msg.behavior || 'smooth');
            break;
          case 'sst:bridge:highlights_restored': {
            const pending = pendingRestoreBatchesRef.current[0];
            if (pending) {
              pending.anchored.push(...msg.anchoredIds);
              pending.detached.push(...msg.detachedIds);
              pending.remaining -= 1;
              if (pending.remaining <= 0) {
                if (pending.timerId !== undefined) {
                  window.clearTimeout(pending.timerId);
                }
                pendingRestoreBatchesRef.current.shift();
                callbacksRef.current.onHighlightsRestored?.(
                  Array.from(new Set(pending.anchored)),
                  Array.from(new Set(pending.detached))
                );
                flushPendingJump();
              }
            } else {
              callbacksRef.current.onHighlightsRestored?.(msg.anchoredIds, msg.detachedIds);
              flushPendingJump();
            }
            break;
          }
          case 'sst:bridge:resize':
            if (typeof msg.height === 'number' && Number.isFinite(msg.height)) {
              setFrameHeight(Math.min(200_000, Math.max(480, Math.ceil(msg.height))));
            }
            break;
          default:
            break;
        }
      };

      const onWindowMessage = (event: MessageEvent) => {
        const win = iframeRef.current?.contentWindow;
        if (!win || event.source !== win) {
          return;
        }
        if (!isLectureToParentMessage(event.data)) {
          return;
        }

        if (event.data.type === 'sst:bridge:ready') {
          portRef.current?.close();
          const channel = new MessageChannel();
          portRef.current = channel.port1;
          channel.port1.onmessage = (portEvent) => handleBridgePayload(portEvent.data);
          channel.port1.start();

          const reducedMotion = Boolean(
            typeof window.matchMedia === 'function' &&
              window.matchMedia('(prefers-reduced-motion: reduce)').matches
          );
          const initMsg: ParentToLectureMessage = {
            type: 'sst:bridge:init',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            theme: themeRef.current,
            settings: { reducedMotion },
          };
          win.postMessage(initMsg, '*', [channel.port2]);
          setReadyTimedOut(false);
          setFrameReady(true);
          if (queuedHighlightsRef.current) {
            dispatchRestoreHighlights(queuedHighlightsRef.current);
          } else {
            flushPendingJump();
          }
          return;
        }

        handleBridgePayload(event.data);
      };

      window.addEventListener('message', onWindowMessage);
      return () => window.removeEventListener('message', onWindowMessage);
    }, [dispatchRestoreHighlights, flushPendingJump]);

    // Sync theme changes into active lecture bridge
    useEffect(() => {
      if (!frameReady) return;
      sendToLecture({
        type: 'sst:bridge:set_theme',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        theme: resolvedTheme,
      });
    }, [frameReady, resolvedTheme, sendToLecture]);

    if (loading) {
      return (
        <div className="space-y-4 py-6" aria-busy="true" aria-label="Loading isolated lecture">
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-64 w-full" rounded="lg" />
          <Skeleton className="h-40 w-full" rounded="lg" />
        </div>
      );
    }

    if (error || !session) {
      return (
        <div className="py-16 px-6 text-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-3">
          <div className="w-10 h-10 rounded-lg bg-rose-500/10 border border-rose-500/20 flex items-center justify-center mx-auto text-rose-500">
            <AlertTriangle className="w-5 h-5" />
          </div>
          <h3 className="text-sm font-semibold text-[var(--text-primary)]">
            Unable to Load Interactive Lecture
          </h3>
          <p className="text-xs text-[var(--text-secondary)] max-w-md mx-auto">
            {error || 'Lecture content session is unavailable.'}
          </p>
          <button
            type="button"
            onClick={fetchSession}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium transition-colors"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Retry Lecture</span>
          </button>
        </div>
      );
    }

    return (
      <div className="w-full overflow-hidden space-y-3">
        {(readyTimedOut || sessionExpired) && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-lg border border-amber-500/30 bg-amber-500/10 text-xs text-amber-900 dark:text-amber-200"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
              <span>
                Lecture session timed out or expired. Reload the session to continue interacting cleanly.
              </span>
            </div>
            <button
              type="button"
              onClick={fetchSession}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold transition-colors"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Reload Session</span>
            </button>
          </div>
        )}
        <iframe
          ref={iframeRef}
          src={session.entry_url}
          title={title}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          scrolling="no"
          style={{ height: frameHeight ? `${frameHeight}px` : '80vh' }}
          className="w-full border-0 block bg-transparent"
          onError={() => setError('Failed to load isolated lecture frame.')}
        />
      </div>
    );
  }
);

IsolatedLectureFrame.displayName = 'IsolatedLectureFrame';
