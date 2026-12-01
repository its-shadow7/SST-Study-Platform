import { useState, useEffect, useCallback, useMemo } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/context/AuthContext';
import { api } from '@/services/apiClient';
import { Comment, CommentListResponse, VoteResponse } from '@/types/comment';
import {
  applyOptimisticVote,
  buildCommentTree,
  reconcileVoteResponse,
} from './commentUtils';

export function useComments(noteId: string) {
  const { user } = useAuth();
  const [flatComments, setFlatComments] = useState<Comment[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [sortMode, setSortMode] = useState<'top' | 'newest'>('top');
  const [quarantineWarning, setQuarantineWarning] = useState<string | null>(null);
  const [highlightedCommentId, setHighlightedCommentId] = useState<string | null>(null);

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
    if (!noteId) return;
    try {
      setLoading(true);
      const res = await api.get<CommentListResponse>(
        `/api/notes/${encodeURIComponent(noteId)}/comments?sort=${sortMode}`
      );
      const commentsWithRank = (res.comments || []).map((c, index) => ({
        ...c,
        initialRank: c.initialRank ?? index,
      }));
      setFlatComments(commentsWithRank);
    } catch (err: any) {
      if (err?.status !== 401) {
        toast.error(err.message || 'Unable to load comments.');
      }
    } finally {
      setLoading(false);
    }
  }, [noteId, sortMode]);

  useEffect(() => {
    void fetchComments();
  }, [fetchComments]);

  const threadedTree = useMemo(
    () => buildCommentTree(flatComments, sortMode),
    [flatComments, sortMode]
  );

  const handlePost = async (content: string, parentId?: string | null) => {
    if (!user) {
      toast.error('Please sign in to join the discussion.');
      return;
    }
    const trimmed = content.trim();
    if (!trimmed) return;

    if (trimmed.length > 1000) {
      toast.error('Comment cannot exceed 1000 characters.');
      return;
    }

    const tempId = `temp-${Date.now()}`;
    const nowIso = new Date().toISOString();
    const optimisticComment: Comment = {
      id: tempId,
      note_id: noteId,
      user_id: user.user_id,
      content: trimmed,
      parent_id: parentId || null,
      score: 0,
      upvoted_by: [],
      downvoted_by: [],
      created_at: nowIso,
      updated_at: nowIso,
      username: user.username,
      avatar_url: user.avatar_url,
      initialRank: parentId ? 999999 : -1,
    };

    const rollbackComments = [...flatComments];
    setFlatComments((prev) => [optimisticComment, ...prev]);

    try {
      const created = await api.post<Comment>(
        `/api/notes/${encodeURIComponent(noteId)}/comments`,
        { content: trimmed, parent_id: parentId || null }
      );

      if (created.status === 'quarantined') {
        const reasonsStr =
          created.moderation_reasons && created.moderation_reasons.length > 0
            ? created.moderation_reasons.join(', ')
            : 'community safety';
        const warningMsg = `comment quarantined for reason (${reasonsStr}) and repeated offence may lead to ban`;
        setQuarantineWarning(warningMsg);
        toast.error(
          `Comment quarantined for reason (${reasonsStr}) and repeated offence may lead to ban.`,
          { duration: 10000 }
        );
      } else {
        setQuarantineWarning(null);
      }

      setFlatComments((prev) =>
        prev.map((c) => (c.id === tempId ? { ...created, initialRank: c.initialRank } : c))
      );
    } catch (err: any) {
      setFlatComments(rollbackComments);
      if (
        err?.status === 400 ||
        err?.message?.toLowerCase()?.includes('community guidelines') ||
        err?.message?.toLowerCase()?.includes('violates')
      ) {
        toast.error('Comment violates community guidelines.');
      } else {
        toast.error(err.message || 'Failed to post comment. Maximum 10 per minute allowed.');
      }
      throw err;
    }
  };

  const handleVote = async (commentId: string, action: 'upvote' | 'downvote') => {
    if (!user) {
      toast.error('Please sign in to vote.');
      return;
    }

    const rollbackComments = [...flatComments];
    setFlatComments((prev) =>
      prev.map((c) => (c.id === commentId ? applyOptimisticVote(c, user.user_id, action) : c))
    );

    try {
      const res = await api.post<VoteResponse>(
        `/api/comments/${encodeURIComponent(commentId)}/vote`,
        { action }
      );
      setFlatComments((prev) =>
        prev.map((c) => (c.id === commentId ? reconcileVoteResponse(c, user.user_id, res) : c))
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
      prev.map((c) =>
        c.id === reportedId
          ? {
              ...c,
              status: 'reported',
              reported_by: [...(c.reported_by || []), user?.user_id || ''],
            }
          : c
      )
    );
  };

  return {
    user,
    flatComments,
    threadedTree,
    loading,
    sortMode,
    setSortMode,
    quarantineWarning,
    setQuarantineWarning,
    highlightedCommentId,
    handlePost,
    handleVote,
    handleDelete,
    markCommentReported,
  };
}
