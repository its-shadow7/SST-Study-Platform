import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { api, ApiError } from '@/services/apiClient';
import { ModerationComment } from '@/types/comment';
import { ModerationAuditLogItem, ModerationAuditLogResponse } from '@/types/note';

interface ModerationQueueResponse {
  queue: ModerationComment[];
  total: number;
  next_cursor?: string | null;
  has_more?: boolean;
}

interface UseModerationDataOptions {
  userId?: string;
  userRole?: string;
  isStaff: boolean;
  mainTab: 'queue' | 'audit';
  onUnauthorized: () => void;
}

export function useModerationData({
  userId,
  userRole,
  isStaff,
  mainTab,
  onUnauthorized,
}: UseModerationDataOptions) {
  const [queue, setQueue] = useState<ModerationComment[]>([]);
  const [queueTotal, setQueueTotal] = useState<number>(0);
  const [queueNextCursor, setQueueNextCursor] = useState<string | null>(null);
  const [queueHasMore, setQueueHasMore] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [queueError, setQueueError] = useState<string | null>(null);
  const [queueAppendError, setQueueAppendError] = useState<string | null>(null);
  const [loadingMoreQueue, setLoadingMoreQueue] = useState<boolean>(false);
  const [resolvingIds, setResolvingIds] = useState<Set<string>>(() => new Set());
  const [filter, setFilter] = useState<'all' | 'reported' | 'quarantined'>('all');

  const [auditLogs, setAuditLogs] = useState<ModerationAuditLogItem[]>([]);
  const [auditNextCursor, setAuditNextCursor] = useState<string | null>(null);
  const [auditHasMore, setAuditHasMore] = useState<boolean>(false);
  const [auditLoading, setAuditLoading] = useState<boolean>(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [auditAppendError, setAuditAppendError] = useState<string | null>(null);
  const [loadingMoreAudit, setLoadingMoreAudit] = useState<boolean>(false);

  const queueReqIdRef = useRef<number>(0);
  const auditReqIdRef = useRef<number>(0);
  const onUnauthorizedRef = useRef(onUnauthorized);
  onUnauthorizedRef.current = onUnauthorized;

  const fetchQueue = useCallback(
    async (cursor?: string | null) => {
      const reqId = ++queueReqIdRef.current;
      try {
        if (cursor) {
          setQueueAppendError(null);
          setLoadingMoreQueue(true);
        } else {
          setQueueError(null);
          setQueueAppendError(null);
          setLoading(true);
        }
        const params = new URLSearchParams({ limit: '25' });
        if (filter !== 'all') params.set('status', filter);
        if (cursor) params.set('cursor', cursor);
        const res = await api.get<ModerationQueueResponse>(
          `/api/moderation/queue?${params.toString()}`
        );
        if (queueReqIdRef.current !== reqId) return;
        const incoming = res.queue || [];
        setQueue((prev) => {
          if (!cursor) return incoming;
          const seen = new Set(prev.map((i) => i.id));
          return [...prev, ...incoming.filter((i) => !seen.has(i.id))];
        });
        setQueueTotal(res.total ?? incoming.length);
        setQueueNextCursor(res.next_cursor ?? null);
        setQueueHasMore(Boolean(res.has_more));
      } catch (err: any) {
        if (queueReqIdRef.current !== reqId) return;
        const apiErr = err as ApiError;
        const msg = apiErr.message || 'Failed to fetch moderation queue.';
        if (cursor) {
          setQueueAppendError(msg);
        } else {
          setQueueError(msg);
        }
        toast.error(msg);
      } finally {
        if (queueReqIdRef.current === reqId) {
          setLoading(false);
          setLoadingMoreQueue(false);
        }
      }
    },
    [filter]
  );

  const fetchAuditLogs = useCallback(async (cursor?: string | null) => {
    const reqId = ++auditReqIdRef.current;
    try {
      if (cursor) {
        setAuditAppendError(null);
        setLoadingMoreAudit(true);
      } else {
        setAuditError(null);
        setAuditAppendError(null);
        setAuditLoading(true);
      }
      const params = new URLSearchParams({ limit: '50' });
      if (cursor) params.set('cursor', cursor);
      const res = await api.get<ModerationAuditLogResponse>(
        `/api/moderation/audit-log?${params.toString()}`
      );
      if (auditReqIdRef.current !== reqId) return;
      const incoming = res.logs || [];
      setAuditLogs((prev) => {
        if (!cursor) return incoming;
        const seen = new Set(prev.map((i) => i.id));
        return [...prev, ...incoming.filter((i) => !seen.has(i.id))];
      });
      setAuditNextCursor(res.next_cursor ?? null);
      setAuditHasMore(Boolean(res.has_more));
    } catch (err: any) {
      if (auditReqIdRef.current !== reqId) return;
      const apiErr = err as ApiError;
      const msg = apiErr.message || 'Failed to fetch moderation audit logs.';
      if (cursor) {
        setAuditAppendError(msg);
      } else {
        setAuditError(msg);
      }
      toast.error(msg);
    } finally {
      if (auditReqIdRef.current === reqId) {
        setAuditLoading(false);
        setLoadingMoreAudit(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!userId) return;
    if (!isStaff) {
      onUnauthorizedRef.current();
      return;
    }
    if (mainTab === 'queue') {
      void fetchQueue();
    } else {
      void fetchAuditLogs();
    }
    return () => {
      queueReqIdRef.current += 1;
      auditReqIdRef.current += 1;
    };
  }, [userId, userRole, isStaff, mainTab, fetchQueue, fetchAuditLogs]);

  const handleResolve = async (commentId: string, action: 'approve' | 'delete') => {
    setResolvingIds((prev) => {
      const next = new Set(prev);
      next.add(commentId);
      return next;
    });
    try {
      await api.post(`/api/moderation/queue/${encodeURIComponent(commentId)}/resolve`, { action });
      toast.success(
        action === 'approve'
          ? 'Comment approved and published to discussion.'
          : 'Comment deleted and content redacted.'
      );
      setQueue((prev) => prev.filter((item) => item.id !== commentId));
      setQueueTotal((prev) => Math.max(0, prev - 1));
    } catch (err: any) {
      const apiErr = err as ApiError;
      toast.error(apiErr.message || `Failed to ${action} comment.`);
    } finally {
      setResolvingIds((prev) => {
        const next = new Set(prev);
        next.delete(commentId);
        return next;
      });
    }
  };

  return {
    queue,
    queueTotal,
    queueNextCursor,
    queueHasMore,
    loading,
    queueError,
    queueAppendError,
    loadingMoreQueue,
    resolvingIds,
    filter,
    setFilter,
    auditLogs,
    auditNextCursor,
    auditHasMore,
    auditLoading,
    auditError,
    auditAppendError,
    loadingMoreAudit,
    fetchQueue,
    fetchAuditLogs,
    handleResolve,
  };
}
