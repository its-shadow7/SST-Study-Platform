import React, { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import rehypeSanitize from 'rehype-sanitize';
import { commentSanitizeSchema, isSafeCommentHref } from './commentSanitize';
import {
  Send,
  Trash2,
  Loader2,
  ArrowUp,
  ArrowDown,
  Reply,
  Flag,
  AlertTriangle,
} from 'lucide-react';
import { RoleBadge } from '@/components/RoleBadge';
import { ThreadedComment } from '@/types/comment';
import { CommentAvatar, CommentCodeBlock } from './CommentMedia';

interface CommentThreadProps {
  comment: ThreadedComment;
  currentUserId?: string;
  onVote: (commentId: string, action: 'upvote' | 'downvote') => void;
  onReply: (content: string, parentId?: string | null) => Promise<boolean>;
  onDelete: (commentId: string) => void;
  onReport: (commentId: string) => void;
  onLoadMoreReplies?: (parentId: string) => Promise<void>;
  loadingRepliesFor?: Record<string, boolean>;
  getRelativeTime: (isoString: string) => string;
  onViewProfile?: (username: string) => void;
  highlightedCommentId?: string | null;
}

export const CommentThread: React.FC<CommentThreadProps> = ({
  comment,
  currentUserId,
  onVote,
  onReply,
  onDelete,
  onReport,
  onLoadMoreReplies,
  loadingRepliesFor,
  getRelativeTime,
  onViewProfile,
  highlightedCommentId,
}) => {
  const [isReplying, setIsReplying] = useState(false);
  const [replyContent, setReplyContent] = useState('');
  const [isSubmittingReply, setIsSubmittingReply] = useState(false);

  const isAuthor = Boolean(currentUserId && currentUserId === comment.user_id);
  const isDeleted = comment.content === '[Deleted]';
  const isHighlighted = Boolean(highlightedCommentId && highlightedCommentId === comment.id);

  const isUpvoted = comment.user_vote === 'upvote';
  const isDownvoted = comment.user_vote === 'downvote';

  const handleSendReply = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (isSubmittingReply || !replyContent.trim()) return;
    setIsSubmittingReply(true);
    try {
      const succeeded = await onReply(replyContent.trim(), comment.id);
      if (succeeded) {
        setReplyContent('');
        setIsReplying(false);
      }
    } finally {
      setIsSubmittingReply(false);
    }
  };

  const handleReplyKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      void handleSendReply();
    }
  };

  return (
    <div className="space-y-3">
      <div
        id={`comment-${comment.id}`}
        className={`group p-4 rounded-xl border transition-all duration-300 scroll-mt-24 ${
          isHighlighted
            ? 'border-blue-500 bg-blue-500/10 shadow-lg shadow-blue-500/20 ring-2 ring-blue-500/50'
            : isDeleted
            ? 'border-zinc-200/60 dark:border-white/5 bg-transparent opacity-60'
            : 'border-zinc-200/80 dark:border-white/10 bg-white dark:bg-transparent hover:border-zinc-300 dark:hover:border-white/20 shadow-sm dark:shadow-none'
        } space-y-2.5`}
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            {!isDeleted && comment.username && onViewProfile ? (
              <button
                type="button"
                className="flex items-center gap-2.5 cursor-pointer group/author text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded"
                aria-label={`View profile of @${comment.username}`}
                onClick={() => onViewProfile(comment.username!)}
              >
                <CommentAvatar
                  avatarUrl={comment.avatar_url}
                  name={comment.username || 'student'}
                />
                <span className="text-xs font-semibold text-zinc-900 dark:text-zinc-200 group-hover/author:text-blue-600 dark:group-hover/author:text-blue-400 group-hover/author:underline underline-offset-2">
                  @{comment.username || 'student'}
                </span>
              </button>
            ) : (
              <>
                <CommentAvatar
                  avatarUrl={isDeleted ? null : comment.avatar_url}
                  name={isDeleted ? 'Deleted' : comment.username || 'student'}
                />
                <span className="text-xs font-semibold text-zinc-900 dark:text-zinc-200">
                  {isDeleted ? 'Deleted User' : `@${comment.username || 'student'}`}
                </span>
              </>
            )}
            <div className="flex items-center gap-2 flex-wrap">
              {!isDeleted && <RoleBadge role={comment.author_role} size="sm" />}
              <span className="text-zinc-400 dark:text-zinc-600 text-xs">•</span>
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                {getRelativeTime(comment.created_at)}
              </span>
            </div>
          </div>

          {isAuthor && !isDeleted && (
            <button
              type="button"
              onClick={() => onDelete(comment.id)}
              title="Delete comment"
              aria-label="Delete comment"
              className="p-1 rounded text-zinc-400 hover:text-red-500 dark:text-zinc-500 dark:hover:text-red-400 hover:bg-zinc-100 dark:hover:bg-white/5 opacity-0 group-hover:opacity-100 focus:opacity-100 transition-all"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        <div className="pl-10 text-sm text-zinc-800 dark:text-zinc-200 leading-relaxed break-words">
          {isDeleted ? (
            <p className="italic text-zinc-400 dark:text-zinc-500 text-xs">[Deleted]</p>
          ) : (
            <ReactMarkdown
              remarkPlugins={[remarkGfm, remarkMath]}
              rehypePlugins={[
                [rehypeSanitize, commentSanitizeSchema],
                [rehypeKatex, { trust: false }],
              ]}
              components={{
                a: ({ href, children, ...props }) =>
                  isSafeCommentHref(href) ? (
                    <a
                      {...props}
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-blue-600 dark:text-blue-400 hover:underline underline-offset-2"
                    >
                      {children}
                    </a>
                  ) : (
                    <span className="text-zinc-500 dark:text-zinc-400">{children}</span>
                  ),
                code({ node, inline, className, children, ...props }: any) {
                  const match = /language-([^\s]+)/.exec(className || '');
                  const codeString = String(children).replace(/\n$/, '');
                  if (!inline && (match || codeString.includes('\n'))) {
                    return <CommentCodeBlock language={match ? match[1] : ''} value={codeString} />;
                  }
                  return (
                    <code
                      className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-white/10 text-emerald-700 dark:text-emerald-300 font-mono text-xs"
                      {...props}
                    >
                      {children}
                    </code>
                  );
                },
                p: ({ ...props }) => <p className="mb-1.5 last:mb-0" {...props} />,
              }}
            >
              {comment.content}
            </ReactMarkdown>
          )}

          {comment.status === 'quarantined' && (
            <div className="mt-3 p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-xs text-rose-700 dark:text-rose-200 flex items-start gap-2.5 animate-in fade-in duration-200">
              <AlertTriangle className="w-4 h-4 text-rose-500 dark:text-rose-400 shrink-0 mt-0.5" />
              <div className="space-y-0.5">
                <p className="font-semibold text-rose-800 dark:text-rose-200">
                  Comment held for moderation review against community guidelines.
                </p>
                <p className="text-[11px] text-rose-600/80 dark:text-rose-300/70">
                  This comment is currently held in the moderation queue and hidden from other students.
                </p>
              </div>
            </div>
          )}
        </div>

        {!isDeleted && comment.status !== 'quarantined' && (
          <div className="pl-10 pt-1 flex items-center gap-3 text-xs">
            <div className="inline-flex items-center rounded-lg border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/[0.02]">
              <button
                type="button"
                aria-pressed={isUpvoted}
                onClick={() => onVote(comment.id, 'upvote')}
                title="Upvote"
                aria-label="Upvote comment"
                className={`p-1 rounded-l-md transition-colors ${
                  isUpvoted
                    ? 'text-orange-600 bg-orange-500/15'
                    : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-white/5'
                }`}
              >
                <ArrowUp className="w-3.5 h-3.5" />
              </button>

              <span
                className={`px-2 text-xs font-mono font-medium select-none ${
                  isUpvoted
                    ? 'text-orange-600 dark:text-orange-500 font-semibold'
                    : isDownvoted
                    ? 'text-blue-600 dark:text-blue-500 font-semibold'
                    : 'text-zinc-600 dark:text-zinc-400'
                }`}
              >
                {comment.score}
              </span>

              <button
                type="button"
                aria-pressed={isDownvoted}
                onClick={() => onVote(comment.id, 'downvote')}
                title="Downvote"
                aria-label="Downvote comment"
                className={`p-1 rounded-r-md transition-colors ${
                  isDownvoted
                    ? 'text-blue-600 bg-blue-500/15'
                    : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-white/5'
                }`}
              >
                <ArrowDown className="w-3.5 h-3.5" />
              </button>
            </div>

            {currentUserId && (
              <button
                type="button"
                onClick={() => setIsReplying((prev) => !prev)}
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-transparent hover:border-zinc-200 dark:hover:border-white/10 text-xs transition-colors ${
                  isReplying
                    ? 'text-zinc-900 bg-zinc-100 dark:text-zinc-200 dark:bg-white/5'
                    : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5'
                }`}
              >
                <Reply className="w-3.5 h-3.5" />
                <span>Reply</span>
              </button>
            )}

            {!isAuthor && (
              <button
                type="button"
                onClick={() => onReport(comment.id)}
                title="Report comment"
                aria-label="Report comment"
                className="flex items-center gap-1.5 px-2 py-1 rounded-md border border-transparent hover:border-red-400/20 text-xs text-zinc-500 hover:text-red-600 dark:hover:text-red-400 hover:bg-red-50 dark:hover:bg-red-400/10 transition-colors ml-auto sm:ml-0"
              >
                <Flag className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Report</span>
              </button>
            )}
          </div>
        )}
      </div>

      {isReplying && (
        <div className="ml-6 md:ml-8 pl-3 md:pl-4 border-l border-zinc-200 dark:border-white/10 animate-in fade-in duration-150">
          <form
            onSubmit={handleSendReply}
            className="rounded-xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-transparent p-3 focus-within:border-zinc-400 dark:focus-within:border-white/20 shadow-sm dark:shadow-none transition-colors"
          >
            <textarea
              aria-label={`Reply to @${comment.username || 'student'}`}
              value={replyContent}
              onChange={(e) => setReplyContent(e.target.value)}
              onKeyDown={handleReplyKeyDown}
              placeholder={`Replying to @${comment.username || 'student'}... (Ctrl+Enter to post)`}
              rows={2}
              maxLength={1000}
              disabled={isSubmittingReply}
              autoFocus
              className="w-full bg-transparent text-xs text-zinc-800 dark:text-zinc-200 placeholder:text-zinc-400 dark:placeholder:text-zinc-500 resize-none outline-none focus:ring-0 leading-relaxed min-h-[52px]"
            />

            <div className="flex items-center justify-between pt-2 border-t border-zinc-100 dark:border-white/5 text-xs">
              <span className="text-[10px] font-mono text-zinc-500 dark:text-zinc-400">
                {replyContent.length} / 1000
              </span>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setIsReplying(false);
                    setReplyContent('');
                  }}
                  className="px-2.5 py-1 rounded-md text-[11px] text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5 transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingReply || !replyContent.trim()}
                  className="flex items-center gap-1.5 px-3 py-1 rounded-md border border-zinc-200 dark:border-white/10 bg-zinc-100 hover:bg-zinc-200 dark:bg-white/5 dark:hover:bg-white/10 active:scale-95 text-[11px] font-medium text-zinc-800 dark:text-zinc-200 disabled:opacity-40 disabled:cursor-not-allowed transition-all"
                >
                  {isSubmittingReply ? (
                    <>
                      <Loader2 className="w-3 h-3 animate-spin" />
                      <span>Posting...</span>
                    </>
                  ) : (
                    <>
                      <Send className="w-3 h-3 text-zinc-500 dark:text-zinc-400" />
                      <span>Reply</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {comment.replies && comment.replies.length > 0 && (
        <div className="ml-6 md:ml-8 pl-3 md:pl-4 border-l border-zinc-200 dark:border-white/10 space-y-3">
          {comment.replies.map((reply) => (
            <CommentThread
              key={reply.id}
              comment={reply}
              currentUserId={currentUserId}
              onVote={onVote}
              onReply={onReply}
              onDelete={onDelete}
              onReport={onReport}
              onLoadMoreReplies={onLoadMoreReplies}
              loadingRepliesFor={loadingRepliesFor}
              getRelativeTime={getRelativeTime}
              onViewProfile={onViewProfile}
              highlightedCommentId={highlightedCommentId}
            />
          ))}
        </div>
      )}

      {comment.has_more_replies && onLoadMoreReplies && (
        <div className="ml-6 md:ml-8 pl-3 md:pl-4">
          <button
            type="button"
            onClick={() => void onLoadMoreReplies(comment.id)}
            disabled={Boolean(loadingRepliesFor?.[comment.id])}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50"
          >
            {loadingRepliesFor?.[comment.id] && <Loader2 className="w-3 h-3 animate-spin" />}
            <span>
              {loadingRepliesFor?.[comment.id]
                ? 'Loading replies...'
                : `Load more replies (${Math.max(
                    1,
                    (comment.reply_count || 0) - (comment.replies?.length || 0)
                  )} remaining)`}
            </span>
          </button>
        </div>
      )}
    </div>
  );
};
