import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '@/services/apiClient';
import { MAX_TIMEOUT_DELAY_MS, READY_TIMEOUT_MS } from './bridgeUtils';

export interface ContentSessionResponse {
  note_id: string;
  version: number;
  entry_url: string;
  expires_at: string;
  bridge_protocol_version: number;
  content_checksum: string;
}

interface UseContentSessionOptions {
  noteId: string;
  version?: number;
  onResetSession?: (lectureChanged: boolean) => void;
}

export function useContentSession({
  noteId,
  version,
  onResetSession,
}: UseContentSessionOptions) {
  const sessionReqIdRef = useRef<number>(0);
  const lastLectureKeyRef = useRef<string>(`${noteId}:${version ?? ''}`);
  const onResetSessionRef = useRef(onResetSession);
  onResetSessionRef.current = onResetSession;

  const [session, setSession] = useState<ContentSessionResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [frameReady, setFrameReady] = useState<boolean>(false);
  const [readyTimedOut, setReadyTimedOut] = useState<boolean>(false);
  const [sessionExpired, setSessionExpired] = useState<boolean>(false);

  const fetchSession = useCallback(async () => {
    const reqId = ++sessionReqIdRef.current;
    const lectureKey = `${noteId}:${version ?? ''}`;
    const lectureChanged = lastLectureKeyRef.current !== lectureKey;
    if (lectureChanged) {
      lastLectureKeyRef.current = lectureKey;
    }

    setLoading(true);
    setSession(null);
    setError(null);
    setReadyTimedOut(false);
    setSessionExpired(false);
    setFrameReady(false);
    onResetSessionRef.current?.(lectureChanged);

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
  }, [noteId, version]);

  useEffect(() => {
    void fetchSession();
    return () => {
      sessionReqIdRef.current += 1;
    };
  }, [fetchSession]);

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
      if (remaining <= 0) {
        setSessionExpired(true);
        return;
      }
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

  return {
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
  };
}
