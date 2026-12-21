import React from 'react';
import { Link } from 'react-router-dom';
import { formatDistanceToNow } from 'date-fns';
import { AlertTriangle, Bot, ExternalLink, Loader2, RefreshCw, ShieldCheck } from 'lucide-react';
import { RoleBadge } from '@/components/RoleBadge';
import { ModerationAuditLogItem } from '@/types/note';

interface ModerationAuditTabProps {
  auditLogs: ModerationAuditLogItem[];
  auditNextCursor: string | null;
  auditHasMore: boolean;
  auditLoading: boolean;
  auditError: string | null;
  auditAppendError: string | null;
  loadingMoreAudit: boolean;
  onFetchAuditLogs: (cursor?: string | null) => void;
}

export const ModerationAuditTab: React.FC<ModerationAuditTabProps> = ({
  auditLogs,
  auditNextCursor,
  auditHasMore,
  auditLoading,
  auditError,
  auditAppendError,
  loadingMoreAudit,
  onFetchAuditLogs,
}) => (
  <div className="space-y-4">
    {auditLoading ? (
      <div className="flex flex-col items-center justify-center py-20 text-zinc-500 dark:text-zinc-400 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
        <span className="text-sm">Loading audit logs...</span>
      </div>
    ) : auditError ? (
      <div
        role="alert"
        className="py-16 px-6 text-center rounded-2xl border border-rose-500/30 bg-rose-500/5 space-y-3"
      >
        <AlertTriangle className="w-6 h-6 text-rose-500 mx-auto" />
        <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
          Failed to Load Audit History
        </h3>
        <p className="text-xs text-zinc-600 dark:text-zinc-400 max-w-md mx-auto">
          {auditError}
        </p>
        <button
          type="button"
          onClick={() => onFetchAuditLogs()}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-xs font-semibold text-white transition-colors"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry Audit Log</span>
        </button>
      </div>
    ) : auditLogs.length === 0 ? (
      <div className="py-20 text-center rounded-2xl border border-zinc-200 dark:border-white/5 bg-white dark:bg-white/[0.01] space-y-3 shadow-sm">
        <div className="w-12 h-12 rounded-2xl bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 flex items-center justify-center text-zinc-500 mx-auto">
          <ShieldCheck className="w-6 h-6" />
        </div>
        <p className="text-base font-semibold text-zinc-800 dark:text-zinc-200">
          No moderation actions recorded yet
        </p>
        <p className="text-xs text-zinc-500 max-w-sm mx-auto">
          Decisions made by moderators or auto-quarantine actions will appear in this audit log.
        </p>
      </div>
    ) : (
      <div className="divide-y divide-zinc-200 dark:divide-white/5 rounded-2xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-zinc-900/40 overflow-hidden shadow-sm dark:shadow-xl">
        {auditLogs.map((log) => {
          const isApproved = log.action === 'approved';
          const isDeleted = log.action === 'deleted';
          const isAuto = log.action.includes('auto') || log.moderator_id === 'system';

          return (
            <div
              key={log.id}
              className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-start justify-between gap-4 hover:bg-zinc-50/80 dark:hover:bg-white/[0.02] transition-colors"
            >
              <div className="space-y-1.5 flex-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`px-2 py-0.5 rounded-md text-[11px] font-semibold border ${
                      isApproved
                        ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20'
                        : isDeleted
                          ? 'bg-rose-500/10 text-rose-700 dark:text-rose-400 border-rose-500/20'
                          : 'bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20'
                    }`}
                  >
                    {log.action.toUpperCase()}
                  </span>

                  <span className="text-xs text-zinc-500 dark:text-zinc-400">by</span>
                  <span className="text-xs font-semibold text-zinc-800 dark:text-zinc-200 flex items-center gap-1.5">
                    {isAuto ? <Bot className="w-3.5 h-3.5 text-blue-500" /> : null}
                    {log.moderator_name}
                  </span>
                  <RoleBadge role={log.moderator_role as any} size="sm" />

                  <span className="text-zinc-300 dark:text-zinc-600">•</span>
                  <span className="text-xs text-zinc-500 font-mono">
                    {formatDistanceToNow(new Date(log.created_at), { addSuffix: true })}
                  </span>
                </div>

                {log.comment_content && (
                  <p className="text-xs text-zinc-700 dark:text-zinc-300 font-mono bg-zinc-50 dark:bg-black/40 px-3 py-2 rounded-lg border border-zinc-200 dark:border-white/5 line-clamp-2">
                    &ldquo;{log.comment_content}&rdquo;
                  </p>
                )}

                {log.reason && (
                  <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
                    <span className="text-zinc-400 dark:text-zinc-500">Reason:</span> {log.reason}
                  </p>
                )}
              </div>

              {log.note_id && (
                <Link
                  to={`/read/${log.note_id}`}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-zinc-50 hover:bg-zinc-100 dark:bg-white/[0.03] dark:hover:bg-white/[0.08] text-[11px] text-blue-600 dark:text-blue-400 hover:underline font-mono shrink-0 transition-colors"
                >
                  <span>{log.note_id}</span>
                  <ExternalLink className="w-3 h-3" />
                </Link>
              )}
            </div>
          );
        })}
        {auditAppendError && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-t border-rose-500/20 bg-rose-500/5 text-xs text-rose-700 dark:text-rose-300"
          >
            <span>{auditAppendError}</span>
            <button
              type="button"
              onClick={() => onFetchAuditLogs(auditNextCursor)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-rose-600 hover:bg-rose-700 text-white font-semibold"
            >
              <RefreshCw className="w-3 h-3" />
              <span>Retry Load More</span>
            </button>
          </div>
        )}
        {auditHasMore && auditNextCursor && (
          <div className="flex justify-center py-3">
            <button
              type="button"
              disabled={loadingMoreAudit}
              onClick={() => onFetchAuditLogs(auditNextCursor)}
              className="px-3.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/[0.06] disabled:opacity-50"
            >
              {loadingMoreAudit ? 'Loading...' : 'Load More'}
            </button>
          </div>
        )}
      </div>
    )}
  </div>
);
