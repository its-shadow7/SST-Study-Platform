import React from 'react';
import { Location } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import { AlertTriangle, ArrowRight, BookOpen, Lock, LogIn, RotateCcw } from 'lucide-react';

export interface QuickJumpGroup {
  term: string;
  subject: string;
  count: number;
  firstNote: NoteIndexItem;
}

interface ReaderLockedViewProps {
  currentTermFormatted: string;
  loadError: string | null;
  yearOfStudy?: number;
  batchYear?: number;
  maxAllowedTerm: number;
  onReturnToTerms: () => void;
}

export const ReaderLockedView: React.FC<ReaderLockedViewProps> = ({
  currentTermFormatted,
  loadError,
  yearOfStudy,
  batchYear,
  maxAllowedTerm,
  onReturnToTerms,
}) => (
  <div className="py-24 text-center space-y-4">
    <div className="w-14 h-14 rounded-2xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center mx-auto text-amber-500 shadow-inner">
      <Lock className="w-7 h-7" />
    </div>
    <h2 className="text-2xl font-bold text-zinc-900 dark:text-zinc-100">
      Access Restricted: {currentTermFormatted}
    </h2>
    <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
      {loadError || (
        <>
          This term is outside your current academic year (Year {yearOfStudy || 1}
          {batchYear ? `, Batch '${String(batchYear).slice(2)}` : ''}). You can only access terms in
          your current and previous years (up to{' '}
          <span className="text-zinc-900 dark:text-zinc-200 font-semibold">
            Term {maxAllowedTerm}
          </span>
          ).
        </>
      )}
    </p>
    <div className="pt-2">
      <button
        type="button"
        onClick={onReturnToTerms}
        className="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors shadow-lg shadow-blue-500/20"
      >
        Return to Allowed Terms
      </button>
    </div>
  </div>
);

interface ReaderAuthRequiredViewProps {
  loadError: string | null;
  location: Location;
  onSignIn: (location: Location) => void;
}

export const ReaderAuthRequiredView: React.FC<ReaderAuthRequiredViewProps> = ({
  loadError,
  location,
  onSignIn,
}) => (
  <div className="py-24 text-center space-y-4">
    <div className="w-12 h-12 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center mx-auto text-amber-500">
      <LogIn className="w-6 h-6" />
    </div>
    <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">
      Session Sign-In Required
    </h2>
    <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
      {loadError}
    </p>
    <div className="flex items-center justify-center gap-3 pt-2">
      <button
        type="button"
        onClick={() => onSignIn(location)}
        className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors"
      >
        <LogIn className="w-3.5 h-3.5" />
        <span>Sign In</span>
      </button>
    </div>
  </div>
);

interface ReaderErrorViewProps {
  loadError: string;
  onRetry: () => void;
  onBrowseTerms: () => void;
}

export const ReaderErrorView: React.FC<ReaderErrorViewProps> = ({
  loadError,
  onRetry,
  onBrowseTerms,
}) => (
  <div className="py-24 text-center space-y-4">
    <div className="w-12 h-12 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-center justify-center mx-auto text-rose-500">
      <AlertTriangle className="w-6 h-6" />
    </div>
    <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">
      Unable to Load Lecture Note
    </h2>
    <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
      {loadError}
    </p>
    <div className="flex items-center justify-center gap-3 pt-2">
      <button
        type="button"
        onClick={onRetry}
        className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors shadow-lg shadow-blue-500/20"
      >
        <RotateCcw className="w-3.5 h-3.5" />
        <span>Retry Note</span>
      </button>
      <button
        type="button"
        onClick={onBrowseTerms}
        className="px-4 py-2 rounded-lg bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 hover:bg-zinc-200 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors"
      >
        Browse Terms
      </button>
    </div>
  </div>
);

interface ReaderEmptyViewProps {
  noteId?: string;
  currentTermFormatted: string;
  quickJumpGroups: QuickJumpGroup[];
  totalTerms: number;
  onJumpToGroup: (group: QuickJumpGroup) => void;
  onBrowseTerms: () => void;
}

export const ReaderEmptyView: React.FC<ReaderEmptyViewProps> = ({
  noteId,
  currentTermFormatted,
  quickJumpGroups,
  totalTerms,
  onJumpToGroup,
  onBrowseTerms,
}) => (
  <div className="py-24 text-center space-y-5">
    <div className="w-14 h-14 rounded-2xl bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 flex items-center justify-center mx-auto text-zinc-500 dark:text-zinc-300 shadow-inner">
      <BookOpen className="w-7 h-7" />
    </div>
    <div className="space-y-1.5">
      <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">
        {noteId && noteId !== 'index' ? 'Note Not Found' : `${currentTermFormatted} Curriculum`}
      </h2>
      <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
        {noteId && noteId !== 'index'
          ? `The requested note ID "${noteId}" is not available in ${currentTermFormatted}.`
          : `No approved lecture notes are currently published for ${currentTermFormatted}. Select an active term below to start studying.`}
      </p>
    </div>

    <div className="pt-2 flex flex-col items-center gap-3 max-w-lg mx-auto">
      {quickJumpGroups.length > 0 && (
        <>
          <span className="text-[11px] text-zinc-600 dark:text-zinc-400 uppercase tracking-wider font-semibold">
            Published Course Curricula
          </span>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full">
            {quickJumpGroups.map((group) => (
              <button
                key={`${group.term}-${group.subject}`}
                type="button"
                onClick={() => onJumpToGroup(group)}
                className="flex items-center justify-between p-3 rounded-xl bg-blue-50 hover:bg-blue-100 dark:bg-blue-600/10 dark:hover:bg-blue-600/20 border border-blue-200 dark:border-blue-500/30 text-left transition-all group"
              >
                <div>
                  <div className="text-xs font-semibold text-blue-800 dark:text-blue-300">
                    {group.term} • {group.subject}
                  </div>
                  <div className="text-[11px] text-zinc-600 dark:text-zinc-400">
                    {group.count} {group.count === 1 ? 'lecture' : 'lectures'}
                  </div>
                </div>
                <ArrowRight className="w-4 h-4 text-blue-600 dark:text-blue-400 group-hover:translate-x-0.5 transition-transform shrink-0 ml-2" />
              </button>
            ))}
          </div>
        </>
      )}
      <button
        type="button"
        onClick={onBrowseTerms}
        className="mt-1 text-xs text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 transition-colors flex items-center gap-1.5"
      >
        <span>Browse all {totalTerms} terms in Curriculum Hub</span>
        <ArrowRight className="w-3 h-3" />
      </button>
    </div>
  </div>
);
