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
  onSelection?: (anchor: AnnotationAnchor, rect: BridgeRect) => void;
  onHighlightClick?: (annotationId: string, rect: BridgeRect) => void;
  onHighlightHover?: (annotationId: string, rect: BridgeRect) => void;
  onHighlightHoverEnd?: (annotationId: string) => void;
  onHighlightsRestored?: (anchoredIds: string[], detachedIds: string[]) => void;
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
    const themeRef = useRef(resolvedTheme);
    themeRef.current = resolvedTheme;
    const callbacksRef = useRef({
      onOutlineChange,
      onSelection,
      onHighlightClick,
      onHighlightHover,
      onHighlightHoverEnd,
      onHighlightsRestored,
    });
    callbacksRef.current = {
      onOutlineChange,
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
    const [frameHeight, setFrameHeight] = useState<number | null>(null);

    const sendToLecture = useCallback((msg: ParentToLectureMessage) => {
      portRef.current?.postMessage(msg);
    }, []);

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
          sendToLecture({
            type: 'sst:bridge:jump_annotation',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            annotationId,
          });
        },
        restoreHighlights(highlights: HighlightRestoreItem[]) {
          sendToLecture({
            type: 'sst:bridge:restore_highlights',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            highlights,
          });
        },
      }),
      [sendToLecture]
    );

    const fetchSession = useCallback(async () => {
      setLoading(true);
      setError(null);
      setFrameReady(false);
      setFrameHeight(null);
      portRef.current?.close();
      portRef.current = null;

      try {
        const suffix = version ? `?version=${encodeURIComponent(String(version))}` : '';
        const res = await api.post<ContentSessionResponse>(
          `/api/notes/${encodeURIComponent(noteId)}/content-session${suffix}`
        );
        setSession(res);
      } catch (err: any) {
        setSession(null);
        setError(err?.message || 'Could not authorize isolated lecture session.');
      } finally {
        setLoading(false);
      }
    }, [noteId, version]);

    useEffect(() => {
      fetchSession();
      return () => {
        portRef.current?.close();
        portRef.current = null;
      };
    }, [fetchSession]);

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

      const handleBridgePayload = (data: unknown) => {
        if (!isLectureToParentMessage(data)) return;
        const msg = data;

        switch (msg.type) {
          case 'sst:bridge:toc':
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
          case 'sst:bridge:highlights_restored':
            callbacksRef.current.onHighlightsRestored?.(msg.anchoredIds, msg.detachedIds);
            break;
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

          const initMsg: ParentToLectureMessage = {
            type: 'sst:bridge:init',
            protocolVersion: BRIDGE_PROTOCOL_VERSION,
            theme: themeRef.current,
          };
          win.postMessage(initMsg, '*', [channel.port2]);
          setFrameReady(true);
          return;
        }

        handleBridgePayload(event.data);
      };

      window.addEventListener('message', onWindowMessage);
      return () => window.removeEventListener('message', onWindowMessage);
    }, []);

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
      <div className="w-full overflow-hidden">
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
