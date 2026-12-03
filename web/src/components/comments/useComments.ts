import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/context/AuthContext';
import { api } from '@/services/apiClient';
import { Comment, CommentListResponse, VoteResponse } from '@/types/comment';
import {
  applyOptimisticVote,
  buildCommentTree,
  reconcileVoteResponse,
} from './commentUtils';

export function useComments(noteId: string, enabled: boolean = true) {
  const { user } = useAuth();
  const [flatComments, setFlatComments] = useState<Comment[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [sortMode, setSortMode] = useState<'top' | 'newest'>('top');
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState<boolean>(false);
  const [loadingMore, setLoadingMore] = useState<boolean>(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const [replyCursors, setReplyCursors] = useState<Record<string, string | null>>({});
  const [loadingRepliesFor, setLoadingRepliesFor] = useState<Record<string, boolean>>({});
  const [quarantineWarning, setQuarantineWarning] = useState<string | null>(null);
  const [highlightedCommentId, setHighlightedCommentId] = useState<string | null>(null);
  const activeFetchSeqRef = useRef<number>(0);
  const recentCreatedRef = useRef<Set<string>>(new Set());

  const targetCommentId = useMemo(() => {
    if (typeof window === 'undefined') return null;
    try {
      const params = new URLSearchParams(window.location.search);
      const q = params.get('commentId');
      if (q) return q;
      if (window.location.hash && window.location.hash.startsWith('#comment-')) {
        return window.location.hash.replace('#comment-', '');
      }
    } catch {
      // Fallback when window location is unavailable
    }
    return null;
  }, []);

  useEffect(() => {
    if (loading || !targetCommentId || flatComments.length === 0) return;

    let clearTimer: ReturnType<typeof setTimeout> | null = null;
    const timer = setTimeout(() => {
      const el = document.getElementById(`comment-${targetCommentId}`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setHighlightedCommentId(targetCommentId);
        clearTimer = setTimeout(() => {
          setHighlightedCommentId((prev) => (prev === targetCommentId ? null : prev));
        }, 4000);
      }
    }, 300);

    return () => {
      clearTimeout(timer);
      if (clearTimer) clearTimeout(clearTimer);
    };
  }, [loading, flatComments, targetCommentId]);

  const fetchComments = useCallback(async () => {
    if (!noteId || !enabled) {
      setLoading(false);
      return;
    }
    const fetchSeq = ++activeFetchSeqRef.current;
    try {
      setLoading(true);
      setNextCursor(null);
      setHasMore(false);
      setLoadMoreError(null);
      setReplyCursors({});
      const query = new URLSearchParams({
        sort: sortMode,
        limit: '20',
      });
      if (targetCommentId) {
        query.set('comment_id', targetCommentId);
      }
      const res = await api.get<CommentListResponse>(
        `/api/notes/${encodeURIComponent(noteId)}/comments?${query.toString()}`
      );
      if (activeFetchSeqRef.current !== fetchSeq) return;
      const commentsWithRank = (res.comments || []).map((c, index) => ({
        ...c,
        initialRank: c.initialRank ?? index,
      }));
      // Preserve any optimistic or just-created comments that raced with an in-flight GET
      setFlatComments((prev) => {
        const freshIds = new Set(commentsWithRank.map((c) => c.id));
        const preserved = prev.filter(
          (c) =>
            !freshIds.has(c.id) &&
            (c.id.startsWith('temp-') || recentCreatedRef.current.has(c.id))
        );
        return [...preserved, ...commentsWithRank];
      });
      const resolvedCursor = res.next_cursor ?? null;
      setNextCursor(resolvedCursor);
      setHasMore(Boolean(res.has_more && resolvedCursor));
    } catch (err: any) {
      if (activeFetchSeqRef.current !== fetchSeq) return;
      if (err?.status !== 401) {
        toast.error(err.message || 'Unable to load comments.');
      }
    } finally {
      if (activeFetchSeqRef.current === fetchSeq) {
        setLoading(false);
      }
    }
  }, [noteId, enabled, sortMode, targetCommentId]);

  const loadMore = useCallback(async () => {
    if (!noteId || !hasMore || !nextCursor || loadingMore) return;
    try {
      setLoadingMore(true);
      setLoadMoreError(null);
      const query = new URLSearchParams({
        sort: sortMode,
        limit: '20',
        cursor: nextCursor,
      });
      const res = await api.get<CommentListResponse>(
        `/api/notes/${encodeURIComponent(noteId)}/comments?${query.toString()}`
      );
      setFlatComments((prev) => {
        const seen = new Set(prev.map((c) => c.id));
        const baseRank = prev.length;
        const fresh = (res.comments || [])
          .filter((c) => !seen.has(c.id))
          .map((c, idx) => ({
            ...c,
            initialRank: c.initialRank ?? baseRank + idx,
          }));
        return [...prev, ...fresh];
      });
      const resolvedCursor = res.next_cursor ?? null;
      setNextCursor(resolvedCursor);
      setHasMore(Boolean(res.has_more && resolvedCursor));
    } catch (err: any) {
      const msg = err?.message || 'Unable to load more comments.';
      setLoadMoreError(msg);
      toast.error(msg);
    } finally {
      setLoadingMore(false);
    }
  }, [noteId, hasMore, nextCursor, loadingMore, sortMode]);

  const loadMoreReplies = useCallback(
    async (parentId: string) => {
      if (!noteId || !parentId || loadingRepliesFor[parentId]) return;
      try {
        setLoadingRepliesFor((prev) => ({ ...prev, [parentId]: true }));
        const query = new URLSearchParams({ limit: '20' });
        const existingCursor = replyCursors[parentId];
        if (existingCursor) {
          query.set('cursor', existingCursor);
        }
        const res = await api.get<CommentListResponse>(
          `/api/notes/${encodeURIComponent(noteId)}/comments/${encodeURIComponent(
            parentId
          )}/replies?${query.toString()}`
        );
        const stillHasMore = Boolean(res.has_more && res.next_cursor);
        setReplyCursors((prev) => ({
          ...prev,
          [parentId]: res.next_cursor ?? null,
        }));
        setFlatComments((prev) => {
          const seen = new Set(prev.map((c) => c.id));
          const updatedParent = prev.map((c) =>
            c.id === parentId ? { ...c, has_more_replies: stillHasMore } : c
          );
          const baseRank = updatedParent.length;
          const fresh = (res.comments || [])
            .filter((c) => !seen.has(c.id))
            .map((c, idx) => ({
              ...c,
              initialRank: c.initialRank ?? baseRank + idx,
            }));
          return [...updatedParent, ...fresh];
        });
      } catch (err: any) {
        toast.error(err?.message || 'Unable to load replies.');
      } finally {
        setLoadingRepliesFor((prev) => ({ ...prev, [parentId]: false }));
      }
    },
    [noteId, loadingRepliesFor, replyCursors]
  );

  useEffect(() => {
    activeFetchSeqRef.current += 1;
    recentCreatedRef.current.clear();
    setFlatComments([]);
    setNextCursor(null);
    setHasMore(false);
    setLoadMoreError(null);
    setReplyCursors({});
  }, [noteId, sortMode]);

  useEffect(() => {
    if (!enabled) return;
    void fetchComments();
  }, [enabled, fetchComments]);

  const threadedTree = useMemo(
    () => buildCommentTree(flatComments, sortMode),
    [flatComments, sortMode]
  );

  const handlePost = async (content: string, parentId?: string | null): Promise<boolean> => {
    if (!user) {
      toast.error('Please sign in to join the discussion.');
      return false;
    }
    const trimmed = content.trim();
    if (!trimmed) return false;

    if (trimmed.length > 1000) {
      toast.error('Comment cannot exceed 1000 characters.');
      return false;
    }

    const tempId = `temp-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const nowIso = new Date().toISOString();
    const optimisticComment: Comment = {
      id: tempId,
      note_id: noteId,
      user_id: user.user_id,
      content: trimmed,
      parent_id: parentId || null,
      score: 0,
      user_vote: null,
      created_at: nowIso,
      updated_at: nowIso,
      username: user.username,
      avatar_url: user.avatar_url,
      initialRank: parentId ? 999999 : -1,
    };

    setFlatComments((prev) => [optimisticComment, ...prev]);

    try {
      const created = await api.post<Comment>(
        `/api/notes/${encodeURIComponent(noteId)}/comments`,
        { content: trimmed, parent_id: parentId || null }
      );

      if (created.status === 'quarantined') {
        const warningMsg =
          'Your comment was held for moderation review before public display.';
        setQuarantineWarning(warningMsg);
        toast.error(warningMsg, { duration: 8000 });
      } else {
        setQuarantineWarning(null);
      }

      recentCreatedRef.current.add(created.id);
      setFlatComments((prev) => {
        const exists = prev.some((c) => c.id === tempId);
        if (exists) {
          return prev.map((c) => (c.id === tempId ? { ...created, initialRank: c.initialRank } : c));
        }
        return prev.some((c) => c.id === created.id)
          ? prev
          : [{ ...created, initialRank: parentId ? 999999 : -1 }, ...prev];
      });
      return true;
    } catch (err: any) {
      setFlatComments((prev) => prev.filter((c) => c.id !== tempId));
      if (
        err?.status === 400 ||
        err?.message?.toLowerCase()?.includes('community guidelines') ||
        err?.message?.toLowerCase()?.includes('violates')
      ) {
        toast.error('Comment violates community guidelines.');
      } else {
        toast.error(err.message || 'Failed to post comment. Maximum 10 per minute allowed.');
      }
      return false;
    }
  };

  const handleVote = async (commentId: string, action: 'upvote' | 'downvote') => {
    if (!user) {
      toast.error('Please sign in to vote.');
      return;
    }

    const rollbackComments = [...flatComments];
    setFlatComments((prev) =>
      prev.map((c) => (c.id === commentId ? applyOptimisticVote(c, action) : c))
    );

    try {
      const res = await api.post<VoteResponse>(
        `/api/comments/${encodeURIComponent(commentId)}/vote`,
        { action }
      );
      setFlatComments((prev) =>
        prev.map((c) => (c.id === commentId ? reconcileVoteResponse(c, res) : c))
      );
    } catch (err: any) {
      setFlatComments(rollbackComments);
      toast.error(err.message || 'Failed to submit vote.');
    }
  };

  const handleDelete = async (commentId: string) => {
    const rollbackComments = [...flatComments];
    const hasChildren = flatComments.some((c) => c.parent_id === commentId);

    if (hasChildren) {
      setFlatComments((prev) =>
        prev.map((c) => (c.id === commentId ? { ...c, content: '[Deleted]' } : c))
      );
    } else {
      setFlatComments((prev) => prev.filter((c) => c.id !== commentId));
    }

    try {
      const res = await api.delete<{ status: string; id: string }>(
        `/api/comments/${encodeURIComponent(commentId)}`
      );
      if (res.status === 'redacted') {
        setFlatComments((prev) =>
          prev.map((c) => (c.id === commentId ? { ...c, content: '[Deleted]' } : c))
        );
      } else {
        setFlatComments((prev) => prev.filter((c) => c.id !== commentId));
      }
      toast.success('Comment deleted.');
    } catch (err: any) {
      setFlatComments(rollbackComments);
      toast.error(err.message || 'Failed to delete comment.');
    }
  };

  const markCommentReported = (reportedId: string) => {
    setFlatComments((prev) =>
      prev.map((c) => (c.id === reportedId ? { ...c, status: 'reported' } : c))
    );
  };

  return {
    user,
    flatComments,
    threadedTree,
    loading,
    sortMode,
    setSortMode,
    hasMore,
    loadingMore,
    loadMoreError,
    loadMore,
    loadMoreReplies,
    loadingRepliesFor,
    quarantineWarning,
    setQuarantineWarning,
    highlightedCommentId,
    handlePost,
    handleVote,
    handleDelete,
    markCommentReported,
  };
}
