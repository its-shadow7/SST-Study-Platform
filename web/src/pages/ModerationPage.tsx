import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import 'katex/dist/katex.min.css';
import { toast } from 'sonner';
import { RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { RoleBadge } from '@/components/RoleBadge';
import { useModerationData } from './moderation/useModerationData';
import { ModerationQueueTab } from './moderation/ModerationQueueTab';
import { ModerationAuditTab } from './moderation/ModerationAuditTab';

export const ModerationPage: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [mainTab, setMainTab] = useState<'queue' | 'audit'>('queue');
  const isStaff = user?.role === 'admin' || user?.role === 'moderator';

  const {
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
  } = useModerationData({
    userId: user?.user_id,
    userRole: user?.role,
    isStaff,
    mainTab,
    onUnauthorized: () => {
      toast.error('Access restricted to moderators and administrators.');
      navigate('/terms');
    },
  });

  if (!isStaff) {
    return null;
  }

  return (
    <div className="min-h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 py-5 px-3 sm:px-5 max-w-7xl mx-auto space-y-4 transition-colors duration-300">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-zinc-200 dark:border-white/[0.08] pb-6">
        <div>
          <div className="flex items-center gap-2 mb-2">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-amber-500/20 bg-amber-500/10 text-xs font-medium text-amber-600 dark:text-amber-400">
              <ShieldAlert className="w-3.5 h-3.5" />
              <span>Moderation Dashboard</span>
            </div>
            <RoleBadge role={user?.role} size="md" />
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-zinc-900 dark:text-zinc-100">
            {mainTab === 'queue' ? 'Community Moderation Queue' : 'Moderation Audit History'}
          </h1>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1">
            {mainTab === 'queue'
              ? 'Review reported and auto-quarantined comments to maintain academic standards across SST Study Platform.'
              : 'Chronological audit trail of automated flags, approval decisions, and redacting actions.'}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void (mainTab === 'queue' ? fetchQueue() : fetchAuditLogs())}
          disabled={loading || auditLoading}
          className="self-start sm:self-auto flex items-center gap-2 px-3.5 py-2 rounded-xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.03] hover:bg-zinc-100 dark:hover:bg-white/[0.08] text-xs font-medium text-zinc-700 dark:text-zinc-200 transition-colors shadow-sm disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${(loading || auditLoading) ? 'animate-spin' : ''}`} />
          <span>{mainTab === 'queue' ? 'Refresh Queue' : 'Refresh Audit Log'}</span>
        </button>
      </div>

      {/* Main Mode Tabs */}
      <div
        role="tablist"
        aria-label="Moderation views"
        className="flex items-center gap-2 border-b border-zinc-200 dark:border-white/[0.06] pb-2"
      >
        <button
          type="button"
          role="tab"
          aria-selected={mainTab === 'queue'}
          onClick={() => setMainTab('queue')}
          className={`flex items-center gap-2 px-4 py-2 text-xs font-semibold rounded-xl transition-all ${
            mainTab === 'queue'
              ? 'bg-amber-500/15 text-amber-800 dark:text-amber-300 border border-amber-500/30 shadow-sm'
              : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5'
          }`}
        >
          <ShieldAlert className="w-4 h-4" />
          <span>Review Queue</span>
          {queueTotal > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-amber-500/20 text-amber-800 dark:text-amber-200 text-[10px] font-mono">
              {queueTotal}
            </span>
          )}
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={mainTab === 'audit'}
          onClick={() => setMainTab('audit')}
          className={`flex items-center gap-2 px-4 py-2 text-xs font-semibold rounded-xl transition-all ${
            mainTab === 'audit'
              ? 'bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-500/30 shadow-sm'
              : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5'
          }`}
        >
          <ShieldCheck className="w-4 h-4" />
          <span>Audit History</span>
          {auditLogs.length > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-blue-500/20 text-blue-800 dark:text-blue-200 text-[10px] font-mono">
              {auditLogs.length}
            </span>
          )}
        </button>
      </div>

      {mainTab === 'queue' ? (
        <ModerationQueueTab
          queue={queue}
          queueTotal={queueTotal}
          queueNextCursor={queueNextCursor}
          queueHasMore={queueHasMore}
          loading={loading}
          queueError={queueError}
          queueAppendError={queueAppendError}
          loadingMoreQueue={loadingMoreQueue}
          resolvingIds={resolvingIds}
          filter={filter}
          onFilterChange={setFilter}
          onFetchQueue={(cursor) => void fetchQueue(cursor)}
          onResolve={(commentId, action) => void handleResolve(commentId, action)}
        />
      ) : (
        <ModerationAuditTab
          auditLogs={auditLogs}
          auditNextCursor={auditNextCursor}
          auditHasMore={auditHasMore}
          auditLoading={auditLoading}
          auditError={auditError}
          auditAppendError={auditAppendError}
          loadingMoreAudit={loadingMoreAudit}
          onFetchAuditLogs={(cursor) => void fetchAuditLogs(cursor)}
        />
      )}
    </div>
  );
};
export default ModerationPage;
