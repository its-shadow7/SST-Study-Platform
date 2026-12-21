import React, { useState, useEffect, useRef } from 'react';
import { toast } from 'sonner';
import {
  MessageSquare,
  Loader2,
  Sparkles,
  Clock,
  Flame,
  AlertTriangle,
  X,
} from 'lucide-react';
import { ReportModal } from './ReportModal';
import { StudentProfileModal } from './StudentProfileModal';
import { CommentForm } from './comments/CommentForm';
import { CommentThread } from './comments/CommentThread';
import { DeleteCommentModal } from './comments/DeleteCommentModal';
import { buildCommentTree, getRelativeTime } from './comments/commentUtils';
import { useComments } from './comments/useComments';

export { buildCommentTree };

interface CommentSectionProps {
  noteId: string;
}

function hasCommentDeepLink(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    const params = new URLSearchParams(window.location.search);
    if (params.get('commentId')) return true;
    return Boolean(window.location.hash && window.location.hash.startsWith('#comment-'));
  } catch {
    return false;
  }
}

export const CommentSection: React.FC<CommentSectionProps> = ({ noteId }) => {
  const sectionRef = useRef<HTMLElement | null>(null);
  const [activatedNoteId, setActivatedNoteId] = useState<string | null>(() =>
    typeof IntersectionObserver === 'undefined' || hasCommentDeepLink() ? noteId : null
  );
  const isActivated =
    activatedNoteId === noteId ||
    typeof IntersectionObserver === 'undefined' ||
    hasCommentDeepLink();

  useEffect(() => {
    if (isActivated || typeof IntersectionObserver === 'undefined') return;
    const node = sectionRef.current;
    if (!node) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setActivatedNoteId(noteId);
          observer.disconnect();
        }
      },
      { rootMargin: '200px 0px', threshold: 0.01 }
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [isActivated, noteId]);

  const {
    user,
    flatComments,
    threadedTree,
    loading,
    initialLoadError,
    retryLoad,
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
  } = useComments(noteId, isActivated);

  const [newComment, setNewComment] = useState<string>('');
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [reportingCommentId, setReportingCommentId] = useState<string | null>(null);
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null);
  const [isDeleting, setIsDeleting] = useState<boolean>(false);
  const [selectedProfileUsername, setSelectedProfileUsername] = useState<string | null>(null);

  const handleRootSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (isSubmitting || !newComment.trim()) return;
    if (!isActivated) setActivatedNoteId(noteId);
    setIsSubmitting(true);
    try {
      const succeeded = await handlePost(newComment, null);
      if (succeeded) {
        setNewComment('');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteConfirmId || isDeleting) return;
    setIsDeleting(true);
    const targetId = deleteConfirmId;
    try {
      await handleDelete(targetId);
      setDeleteConfirmId(null);
    } finally {
      setIsDeleting(false);
    }
  };

  const handleOpenReport = (commentId: string) => {
    if (!user) {
      toast.error('Please sign in to report comments.');
      return;
    }
    setReportingCommentId(commentId);
  };

  return (
    <section
      ref={sectionRef}
      aria-label="Discussion"
      className="mt-14 pt-8 border-t border-zinc-200 dark:border-white/10 space-y-6"
    >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <MessageSquare className="w-5 h-5 text-zinc-500 dark:text-zinc-400" />
          <h3 className="text-base font-semibold tracking-tight text-zinc-900 dark:text-zinc-100">
            Discussion
          </h3>
          <span className="px-2 py-0.5 text-xs font-mono rounded-full bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 text-zinc-600 dark:text-zinc-400">
            {flatComments.length}
          </span>
        </div>

        <div className="inline-flex items-center rounded-lg border border-zinc-200 dark:border-white/10 bg-zinc-100/50 dark:bg-transparent p-0.5 text-xs self-start sm:self-auto">
          <button
            onClick={() => setSortMode('top')}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition-all ${
              sortMode === 'top'
                ? 'bg-white dark:bg-white/10 text-zinc-900 dark:text-zinc-100 font-medium shadow-sm'
                : 'text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5'
            }`}
          >
            <Flame className="w-3.5 h-3.5" />
            <span>Top</span>
          </button>
          <button
            onClick={() => setSortMode('newest')}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition-all ${
              sortMode === 'newest'
                ? 'bg-white dark:bg-white/10 text-zinc-900 dark:text-zinc-100 font-medium shadow-sm'
                : 'text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5'
            }`}
          >
            <Clock className="w-3.5 h-3.5" />
            <span>Newest</span>
          </button>
        </div>
      </div>

      <CommentForm
        user={user}
        value={newComment}
        isSubmitting={isSubmitting}
        onChange={setNewComment}
        onSubmit={handleRootSubmit}
      />

      {quarantineWarning && (
        <div className="p-3.5 rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-200 flex items-start gap-3 shadow-lg shadow-rose-950/20 animate-in fade-in slide-in-from-bottom-2 duration-200">
          <AlertTriangle className="w-4 h-4 text-rose-500 dark:text-rose-400 shrink-0 mt-0.5" />
          <div className="flex-1 space-y-0.5">
            <p className="text-xs font-semibold text-rose-800 dark:text-rose-200">
              {quarantineWarning}
            </p>
            <p className="text-[11px] text-rose-600/80 dark:text-rose-300/70">
              Your message was flagged by automated content safety and held for moderation review.
            </p>
          </div>
          <button
            onClick={() => setQuarantineWarning(null)}
            className="text-rose-500 hover:text-rose-700 dark:text-rose-400 dark:hover:text-rose-200 p-1 rounded-md hover:bg-rose-500/20 transition-colors"
            title="Dismiss notice"
            aria-label="Dismiss notice"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      <div className="space-y-4 pt-2">
        {!isActivated ? (
          <div className="py-8 text-center rounded-xl border border-zinc-200/80 dark:border-white/5 bg-zinc-50/40 dark:bg-transparent space-y-2.5">
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              Discussion loads automatically when scrolled into view.
            </p>
            <button
              type="button"
              onClick={() => setActivatedNoteId(noteId)}
              className="px-3.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-100 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-200 transition-colors"
            >
              Load discussion
            </button>
          </div>
        ) : loading && threadedTree.length === 0 ? (
          <div className="flex items-center justify-center py-10 text-zinc-500 dark:text-zinc-400 gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-zinc-400" />
            <span className="text-xs">Loading comments...</span>
          </div>
        ) : initialLoadError && threadedTree.length === 0 ? (
          <div
            role="alert"
            className="py-8 px-4 text-center rounded-xl border border-rose-500/30 bg-rose-500/5 space-y-2.5"
          >
            <AlertTriangle className="w-5 h-5 text-rose-500 mx-auto" />
            <p className="text-xs font-medium text-zinc-800 dark:text-zinc-200">{initialLoadError}</p>
            <button
              type="button"
              onClick={() => void retryLoad()}
              className="px-3 py-1.5 rounded-lg border border-rose-500/30 bg-white dark:bg-white/10 text-xs font-medium text-rose-700 dark:text-rose-200 hover:bg-rose-50 dark:hover:bg-white/20 transition-colors"
            >
              Retry
            </button>
          </div>
        ) : threadedTree.length === 0 ? (
          <div className="py-10 text-center rounded-xl border border-zinc-200/80 dark:border-white/5 bg-zinc-50/40 dark:bg-transparent space-y-2">
            <Sparkles className="w-5 h-5 text-zinc-400 dark:text-zinc-500 mx-auto" />
            <p className="text-sm text-zinc-600 dark:text-zinc-400">No comments yet.</p>
            <p className="text-xs text-zinc-400 dark:text-zinc-500">
              Be the first student to start the discussion for this lecture note.
            </p>
          </div>
        ) : (
          threadedTree.map((rootComment) => (
            <CommentThread
              key={rootComment.id}
              comment={rootComment}
              currentUserId={user?.user_id}
              onVote={handleVote}
              onReply={handlePost}
              onDelete={(commentId) => setDeleteConfirmId(commentId)}
              onReport={handleOpenReport}
              onLoadMoreReplies={loadMoreReplies}
              loadingRepliesFor={loadingRepliesFor}
              getRelativeTime={getRelativeTime}
              onViewProfile={(uname) => setSelectedProfileUsername(uname)}
              highlightedCommentId={highlightedCommentId}
            />
          ))
        )}

        {!loading && loadMoreError && (
          <div className="flex items-center justify-between gap-3 px-4 py-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 text-xs text-rose-700 dark:text-rose-200">
            <span>{loadMoreError}</span>
            <button
              type="button"
              onClick={() => void loadMore()}
              className="px-2.5 py-1 rounded-md font-medium bg-white dark:bg-white/10 border border-rose-500/30 hover:bg-rose-50 dark:hover:bg-white/20 transition-colors"
            >
              Retry
            </button>
          </div>
        )}

        {!loading && hasMore && (
          <div className="pt-2 flex justify-center">
            <button
              type="button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50 hover:bg-zinc-100 dark:bg-white/[0.03] dark:hover:bg-white/[0.07] text-xs font-medium text-zinc-700 dark:text-zinc-200 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {loadingMore && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{loadingMore ? 'Loading more comments...' : 'Load more comments'}</span>
            </button>
          </div>
        )}
      </div>

      <ReportModal
        isOpen={Boolean(reportingCommentId)}
        commentId={reportingCommentId || ''}
        onClose={() => setReportingCommentId(null)}
        onReportSubmitted={markCommentReported}
      />

      <DeleteCommentModal
        isOpen={Boolean(deleteConfirmId)}
        isDeleting={isDeleting}
        onCancel={() => setDeleteConfirmId(null)}
        onConfirm={handleConfirmDelete}
      />

      {selectedProfileUsername && (
        <StudentProfileModal
          username={selectedProfileUsername}
          onClose={() => setSelectedProfileUsername(null)}
        />
      )}
    </section>
  );
};
export default CommentSection;
