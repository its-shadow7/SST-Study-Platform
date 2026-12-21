import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import rehypeSanitize from 'rehype-sanitize';
import { formatDistanceToNow } from 'date-fns';
import {
  AlertTriangle,
  Bot,
  Check,
  Flag,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { commentSanitizeSchema, isSafeCommentHref } from '@/components/comments/commentSanitize';
import { RoleBadge } from '@/components/RoleBadge';
import { ModerationComment } from '@/types/comment';

interface ModerationQueueTabProps {
  queue: ModerationComment[];
  queueTotal: number;
  queueNextCursor: string | null;
  queueHasMore: boolean;
  loading: boolean;
  queueError: string | null;
  queueAppendError: string | null;
  loadingMoreQueue: boolean;
  resolvingIds: Set<string>;
  filter: 'all' | 'reported' | 'quarantined';
  onFilterChange: (filter: 'all' | 'reported' | 'quarantined') => void;
  onFetchQueue: (cursor?: string | null) => void;
  onResolve: (commentId: string, action: 'approve' | 'delete') => void;
}

export const ModerationQueueTab: React.FC<ModerationQueueTabProps> = ({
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
  onFilterChange,
  onFetchQueue,
  onResolve,
}) => {
  const filteredQueue = queue.filter((item) => {
    if (filter === 'reported') return item.status === 'reported';
    if (filter === 'quarantined') return item.status === 'quarantined';
    return true;
  });

  const showExactStatusCounts = filter === 'all' && !queueHasMore;
  const quarantinedCount = queue.filter((item) => item.status === 'quarantined').length;
  const reportedCount = queue.filter((item) => item.status === 'reported').length;

  return (
    <div className="space-y-6">
      {/* Filter Tabs & Summary Counters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex items-center rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-100/70 dark:bg-white/[0.02] p-1 text-xs">
          <button
            type="button"
            aria-pressed={filter === 'all'}
            onClick={() => onFilterChange('all')}
            className={`px-3 py-1.5 rounded-lg font-medium transition-all ${
              filter === 'all'
                ? 'bg-white dark:bg-white/10 text-zinc-900 dark:text-zinc-100 shadow-sm'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
            }`}
          >
            {filter === 'all' ? `All Pending (${queueTotal})` : 'All Pending'}
          </button>
          <button
            type="button"
            aria-pressed={filter === 'reported'}
            onClick={() => onFilterChange('reported')}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-medium transition-all ${
              filter === 'reported'
                ? 'bg-amber-500/20 text-amber-800 dark:text-amber-300 border border-amber-500/30'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
            }`}
          >
            <Flag className="w-3 h-3 text-amber-500 dark:text-amber-400" />
            <span>
              Reported
              {filter === 'reported'
                ? ` (${queueTotal})`
                : showExactStatusCounts
                  ? ` (${reportedCount})`
                  : ''}
            </span>
          </button>
          <button
            type="button"
            aria-pressed={filter === 'quarantined'}
            onClick={() => onFilterChange('quarantined')}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-medium transition-all ${
              filter === 'quarantined'
                ? 'bg-rose-500/20 text-rose-800 dark:text-rose-300 border border-rose-500/30'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
            }`}
          >
            <Bot className="w-3 h-3 text-rose-500 dark:text-rose-400" />
            <span>
              Auto-Quarantined
              {filter === 'quarantined'
                ? ` (${queueTotal})`
                : showExactStatusCounts
                  ? ` (${quarantinedCount})`
                  : ''}
            </span>
          </button>
        </div>

        <span className="text-xs text-zinc-600 dark:text-zinc-400 font-mono">
          Pending Moderation ({queueTotal})
        </span>
      </div>

      {/* Queue Item List */}
      {loading ? (
        <div className="flex flex-col items-center justify-center py-20 text-zinc-500 dark:text-zinc-400 gap-3">
          <Loader2 className="w-6 h-6 animate-spin text-amber-500" />
          <span className="text-sm">Loading moderation queue...</span>
        </div>
      ) : queueError ? (
        <div
          role="alert"
          className="py-16 px-6 text-center rounded-2xl border border-rose-500/30 bg-rose-500/5 space-y-3"
        >
          <AlertTriangle className="w-6 h-6 text-rose-500 mx-auto" />
          <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
            Failed to Load Moderation Queue
          </h3>
          <p className="text-xs text-zinc-600 dark:text-zinc-400 max-w-md mx-auto">
            {queueError}
          </p>
          <button
            type="button"
            onClick={() => onFetchQueue()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-700 text-xs font-semibold text-white transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Retry Queue</span>
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {filteredQueue.length === 0 ? (
            <div className="py-20 text-center rounded-2xl border border-zinc-200 dark:border-white/5 bg-white dark:bg-white/[0.01] space-y-3 shadow-sm">
              <div className="w-12 h-12 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-600 dark:text-emerald-400 mx-auto">
                <ShieldCheck className="w-6 h-6" />
              </div>
              <h3 className="text-base font-semibold text-zinc-800 dark:text-zinc-200">
                Moderation Queue is Clean
              </h3>
              <p className="text-xs text-zinc-500 dark:text-zinc-400 max-w-sm mx-auto">
                There are currently no reported or quarantined comments matching this view in loaded items.
              </p>
            </div>
          ) : (
            filteredQueue.map((item) => {
              const isQuarantined = item.status === 'quarantined';
              const isResolving = resolvingIds.has(item.id);

              return (
                <div
                  key={item.id}
                  className="p-5 rounded-2xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.02] shadow-sm hover:border-zinc-300 dark:hover:border-white/20 transition-all space-y-4"
                >
                  {/* Meta Header */}
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-100 dark:border-white/[0.06] pb-3">
                    <div className="flex items-center gap-3">
                      <div className="w-8 h-8 rounded-full bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-white/10 flex items-center justify-center text-xs font-bold text-zinc-700 dark:text-zinc-200">
                        {(item.username || 'U').charAt(0).toUpperCase()}
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                            @{item.username || 'student'}
                          </span>
                          <RoleBadge role={item.author_role} size="sm" />
                        </div>
                        <span className="text-[11px] text-zinc-500 font-mono">
                          Posted{' '}
                          {item.created_at
                            ? formatDistanceToNow(new Date(item.created_at), { addSuffix: true })
                            : 'recently'}
                        </span>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {isQuarantined ? (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/20">
                          <Bot className="w-3.5 h-3.5" />
                          <span>Auto-Quarantined</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/20">
                          <Flag className="w-3.5 h-3.5" />
                          <span>Reported ({item.reported_by?.length || 1})</span>
                        </span>
                      )}

                      <span className="text-xs text-zinc-500 font-mono">ID: {item.id.slice(0, 8)}</span>
                    </div>
                  </div>

                  {/* Flagged Reasons */}
                  {item.moderation_reasons && item.moderation_reasons.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2 p-3 rounded-xl bg-amber-50 dark:bg-amber-500/[0.04] border border-amber-200 dark:border-amber-500/10 text-xs">
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400 shrink-0" />
                      <span className="font-semibold text-amber-800 dark:text-amber-300">
                        Flagged Categories / Reasons:
                      </span>
                      {item.moderation_reasons.map((reason, idx) => (
                        <span
                          key={idx}
                          className="px-2 py-0.5 rounded-md bg-amber-100 dark:bg-amber-500/10 text-amber-800 dark:text-amber-300 border border-amber-300 dark:border-amber-500/20 text-[11px] font-mono"
                        >
                          {reason}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Comment Content */}
                  <div className="p-4 rounded-xl border border-zinc-200/80 dark:border-white/5 bg-zinc-50 dark:bg-black/40 text-sm text-zinc-800 dark:text-zinc-200 leading-relaxed font-sans break-words">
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
                      }}
                    >
                      {item.content}
                    </ReactMarkdown>
                  </div>

                  {/* Action Bar */}
                  <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                    <span className="text-[11px] text-zinc-500 font-mono">
                      Target Note: <span className="text-zinc-700 dark:text-zinc-400">{item.note_id}</span>
                    </span>

                    <div className="flex items-center gap-2.5">
                      <button
                        type="button"
                        onClick={() => onResolve(item.id, 'approve')}
                        disabled={isResolving}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold text-emerald-700 dark:text-emerald-400 bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-500/10 dark:hover:bg-emerald-500/20 border border-emerald-300 dark:border-emerald-500/20 transition-all disabled:opacity-50"
                      >
                        <Check className="w-3.5 h-3.5" />
                        <span>Approve &amp; Publish</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => onResolve(item.id, 'delete')}
                        disabled={isResolving}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold text-rose-700 dark:text-rose-400 bg-rose-50 hover:bg-rose-100 dark:bg-rose-500/10 dark:hover:bg-rose-500/20 border border-rose-300 dark:border-rose-500/20 transition-all disabled:opacity-50"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        <span>Delete &amp; Redact</span>
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
          {queueAppendError && (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 rounded-xl border border-rose-500/30 bg-rose-500/5 text-xs text-rose-700 dark:text-rose-300"
            >
              <span>{queueAppendError}</span>
              <button
                type="button"
                onClick={() => onFetchQueue(queueNextCursor)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-rose-600 hover:bg-rose-700 text-white font-semibold"
              >
                <RefreshCw className="w-3 h-3" />
                <span>Retry Load More</span>
              </button>
            </div>
          )}
          {queueHasMore && queueNextCursor && (
            <div className="flex items-center justify-between pt-2">
              <span className="text-xs text-zinc-500">
                Showing {queue.length} of {queueTotal}
              </span>
              <button
                type="button"
                disabled={loadingMoreQueue}
                onClick={() => onFetchQueue(queueNextCursor)}
                className="px-3.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/[0.06] disabled:opacity-50"
              >
                {loadingMoreQueue ? 'Loading...' : 'Load More'}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
