import React, { useEffect, useRef, useState, useCallback, useImperativeHandle } from 'react';
import { useTheme } from '@/context/ThemeContext';
import {
  AnnotationAnchor,
  BRIDGE_PROTOCOL_VERSION,
  BridgeRect,
  HighlightRestoreItem,
  LectureOutlineItem,
  ParentToLectureMessage,
  isLectureToParentMessage,
} from '@sst/lecture-bridge';
import { AlertTriangle, RotateCcw } from 'lucide-react';
import { Skeleton } from '@/shared/ui';
import {
  HIGHLIGHT_BATCH_MAX_BYTES,
  RESTORE_ACK_TIMEOUT_MS,
  chunkHighlightRestoreBatches,
  findScrollContainer,
} from './bridgeUtils';
import { ContentSessionResponse, useContentSession } from './useContentSession';

export type { ContentSessionResponse };
export { chunkHighlightRestoreBatches };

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
  onFrameReady?: () => void;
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
      onFrameReady,
    },
    ref
  ) => {
    const { resolvedTheme } = useTheme();
    const iframeRef = useRef<HTMLIFrameElement | null>(null);
    const portRef = useRef<MessagePort | null>(null);
    const handshakeCompletedRef = useRef<boolean>(false);
    const hasPortResizeRef = useRef<boolean>(false);
    const droppedRestoreAcksRef = useRef<number>(0);
    const pendingRestoreBatchesRef = useRef<
      Array<{ remaining: number; anchored: string[]; detached: string[]; timerId?: number }>
    >([]);
    const queuedHighlightsRef = useRef<HighlightRestoreItem[] | null>(null);
    const pendingJumpAnnotationIdRef = useRef<string | null>(null);
    const outlineItemsRef = useRef<LectureOutlineItem[]>([]);
    const lastActiveSectionRef = useRef<string>('');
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
      onFrameReady,
    });
    callbacksRef.current = {
      onOutlineChange,
      onActiveSectionChange,
      onSelection,
      onHighlightClick,
      onHighlightHover,
      onHighlightHoverEnd,
      onHighlightsRestored,
      onFrameReady,
    };

    const [frameHeight, setFrameHeight] = useState<number | null>(null);

    const clearPendingRestoreTimers = useCallback(() => {
      pendingRestoreBatchesRef.current.forEach((entry) => {
        if (entry.timerId !== undefined) {
          window.clearTimeout(entry.timerId);
        }
      });
      pendingRestoreBatchesRef.current = [];
    }, []);

    const resetBridgeState = useCallback(
      (lectureChanged: boolean) => {
        setFrameHeight(null);
        clearPendingRestoreTimers();
        droppedRestoreAcksRef.current = 0;
        handshakeCompletedRef.current = false;
        hasPortResizeRef.current = false;
        queuedHighlightsRef.current = null;
        pendingJumpAnnotationIdRef.current = null;
        outlineItemsRef.current = [];
        lastActiveSectionRef.current = '';
        if (lectureChanged) {
          callbacksRef.current.onOutlineChange?.([]);
          callbacksRef.current.onActiveSectionChange?.('');
        }
        if (portRef.current) {
          portRef.current.onmessage = null;
          portRef.current.close();
          portRef.current = null;
        }
      },
      [clearPendingRestoreTimers]
    );

    const {
      session,
      loading,
      error,
      setError,
      frameReady,
      setFrameReady,
      readyTimedOut,
      setReadyTimedOut,
      sessionExpired,
      fetchSession,
    } = useContentSession({
      noteId,
      version,
      onResetSession: resetBridgeState,
    });

    useEffect(() => {
      return () => {
        clearPendingRestoreTimers();
        handshakeCompletedRef.current = false;
        hasPortResizeRef.current = false;
        if (portRef.current) {
          portRef.current.onmessage = null;
          portRef.current.close();
          portRef.current = null;
        }
      };
    }, [clearPendingRestoreTimers]);

    const sendToLecture = useCallback((msg: ParentToLectureMessage) => {
      portRef.current?.postMessage(msg);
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
          droppedRestoreAcksRef.current += entry.remaining;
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
            if (droppedRestoreAcksRef.current > 0) {
              droppedRestoreAcksRef.current -= 1;
              return;
            }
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
              hasPortResizeRef.current = true;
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
        // Sandboxed iframes without allow-same-origin always emit opaque 'null' origin
        if (event.origin !== 'null') {
          return;
        }
        if (!isLectureToParentMessage(event.data)) {
          return;
        }

        if (event.data.type !== 'sst:bridge:ready') {
          // Legacy published lecture bundles emit sst:bridge:resize before MessagePort
          // attachment and cache lastReportedHeight, suppressing the initial post-init resize.
          // Accept window-level resize only after handshake and before the first MessagePort resize.
          if (
            event.data.type === 'sst:bridge:resize' &&
            handshakeCompletedRef.current &&
            !hasPortResizeRef.current &&
            typeof event.data.height === 'number' &&
            Number.isFinite(event.data.height)
          ) {
            setFrameHeight(Math.min(200_000, Math.max(480, Math.ceil(event.data.height))));
          }
          // Reject all other non-ready window.message payloads (before and after handshake);
          // protocol messages must arrive exclusively over the transferred MessagePort.
          return;
        }
        if (handshakeCompletedRef.current) {
          return;
        }
        handshakeCompletedRef.current = true;
        if (portRef.current) {
          portRef.current.onmessage = null;
          portRef.current.close();
        }
        const channel = new MessageChannel();
        portRef.current = channel.port1;
        channel.port1.onmessage = (portEvent) => {
          if (portRef.current !== channel.port1) {
            return;
          }
          handleBridgePayload(portEvent.data);
        };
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
        channel.port1.postMessage({
          type: 'sst:bridge:request_outline',
          protocolVersion: BRIDGE_PROTOCOL_VERSION,
        });
        setReadyTimedOut(false);
        setFrameReady(true);
        callbacksRef.current.onFrameReady?.();
        if (queuedHighlightsRef.current) {
          dispatchRestoreHighlights(queuedHighlightsRef.current);
        } else {
          flushPendingJump();
        }
      };

      window.addEventListener('message', onWindowMessage);
      return () => window.removeEventListener('message', onWindowMessage);
    }, [dispatchRestoreHighlights, flushPendingJump, setFrameReady, setReadyTimedOut]);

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
            onClick={() => void fetchSession()}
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
              onClick={() => void fetchSession()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold transition-colors"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Reload Session</span>
            </button>
          </div>
        )}
        <iframe
          key={session.entry_url}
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
