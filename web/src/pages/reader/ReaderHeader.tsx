import React from 'react';
import { Note } from '@/types/note';
import {
  AlignJustify,
  AlignLeft,
  Bookmark as BookmarkIcon,
  Calendar,
  Check,
  FileEdit,
  Share2,
  Tag,
} from 'lucide-react';

interface ReaderHeaderProps {
  note: Note;
  isHtmlPackage: boolean;
  bookmarked: boolean;
  isStaff: boolean;
  linkCopied: boolean;
  density: 'compact' | 'comfortable';
  onToggleBookmark: () => void;
  onEditLecture: () => void;
  onCopyLink: () => void;
  onChangeDensity: (density: 'compact' | 'comfortable') => void;
}

export const ReaderHeader: React.FC<ReaderHeaderProps> = ({
  note,
  isHtmlPackage,
  bookmarked,
  isStaff,
  linkCopied,
  density,
  onToggleBookmark,
  onEditLecture,
  onCopyLink,
  onChangeDensity,
}) => {
  if (isHtmlPackage) {
    return (
      <>
        <h1 className="sr-only">{note.topic_title}</h1>
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="px-2 py-0.5 rounded-md font-mono font-bold bg-blue-500/10 text-blue-700 dark:text-blue-400 border border-blue-500/20">
              {note.subject_code}
            </span>
            <span className="px-2 py-0.5 rounded-md bg-zinc-100 dark:bg-white/5 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-white/10 font-mono">
              {note.term}
            </span>
            {note.last_updated && (
              <span className="hidden sm:inline-flex items-center gap-1.5 text-zinc-500 dark:text-zinc-400 font-mono pl-1">
                <Calendar className="w-3.5 h-3.5 text-zinc-400" />
                <span>{note.last_updated.slice(0, 10)}</span>
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onToggleBookmark}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-xs font-medium transition-all ${
                bookmarked
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20'
                  : 'border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-zinc-700 dark:text-zinc-300'
              }`}
            >
              <BookmarkIcon
                className={`w-3.5 h-3.5 ${
                  bookmarked ? 'fill-amber-500 dark:fill-amber-400 text-amber-500 dark:text-amber-400' : ''
                }`}
              />
              <span>{bookmarked ? 'Bookmarked' : 'Bookmark'}</span>
            </button>

            {isStaff && (
              <button
                type="button"
                onClick={onEditLecture}
                className="flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors"
                title="Edit this lecture in Note Studio"
              >
                <FileEdit className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
                <span>Edit Lecture</span>
              </button>
            )}

            <button
              type="button"
              onClick={onCopyLink}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs text-zinc-700 dark:text-zinc-300 transition-colors"
              title="Copy link to note"
            >
              {linkCopied ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                  <span className="text-emerald-600 dark:text-emerald-400">Copied!</span>
                </>
              ) : (
                <>
                  <Share2 className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
                  <span>Share</span>
                </>
              )}
            </button>
          </div>
        </div>
      </>
    );
  }

  return (
    <div className="space-y-4 border-b border-zinc-200 dark:border-white/[0.08] pb-6">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="px-2.5 py-0.5 rounded-md font-mono font-bold bg-blue-500/10 text-blue-700 dark:text-blue-400 border border-blue-500/20">
          {note.subject_code}
        </span>
        <span className="px-2.5 py-0.5 rounded-md bg-zinc-100 dark:bg-white/5 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-white/10 font-mono">
          {note.term}
        </span>
      </div>

      <h1
        className={`${
          density === 'compact' ? 'text-2xl sm:text-3xl' : 'text-3xl sm:text-4xl'
        } font-semibold tracking-tight leading-snug pt-1 text-zinc-900 dark:text-zinc-100 transition-all`}
      >
        {note.topic_title}
      </h1>

      <p
        className={`${
          density === 'compact' ? 'text-sm p-3' : 'text-base p-4'
        } text-zinc-700 dark:text-zinc-300 leading-relaxed bg-zinc-50 dark:bg-white/[0.02] border border-zinc-200 dark:border-white/[0.06] rounded-xl shadow-sm dark:shadow-none transition-all`}
      >
        {note.summary}
      </p>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onToggleBookmark}
            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg border text-xs font-medium transition-all shadow-sm dark:shadow-none ${
              bookmarked
                ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 shadow-sm'
                : 'border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-zinc-700 dark:text-zinc-300'
            }`}
          >
            <BookmarkIcon
              className={`w-4 h-4 ${
                bookmarked ? 'fill-amber-500 dark:fill-amber-400 text-amber-500 dark:text-amber-400' : ''
              }`}
            />
            <span>{bookmarked ? 'Bookmarked' : 'Bookmark Note'}</span>
          </button>

          {isStaff && (
            <button
              type="button"
              onClick={onEditLecture}
              className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm dark:shadow-none"
              title="Edit this lecture in Note Studio"
            >
              <FileEdit className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
              <span>Edit Lecture</span>
            </button>
          )}

          <button
            type="button"
            onClick={onCopyLink}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm dark:shadow-none"
            title="Copy link to note"
          >
            {linkCopied ? (
              <>
                <Check className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                <span className="text-emerald-600 dark:text-emerald-400">Copied!</span>
              </>
            ) : (
              <>
                <Share2 className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
                <span>Share</span>
              </>
            )}
          </button>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex items-center p-0.5 rounded-lg bg-zinc-100 dark:bg-white/[0.04] border border-zinc-200 dark:border-white/10 text-xs shadow-sm">
            <button
              type="button"
              aria-pressed={density === 'compact'}
              onClick={() => onChangeDensity('compact')}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition-all ${
                density === 'compact'
                  ? 'bg-blue-600/15 dark:bg-blue-600/25 text-blue-700 dark:text-blue-400 border border-blue-500/30 font-semibold shadow-sm'
                  : 'text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
              }`}
              title="Compact density: tighter line height & spacing to read more content at once"
              aria-label="Compact reading density"
            >
              <AlignJustify className="w-3.5 h-3.5" />
              <span>Compact</span>
            </button>
            <button
              type="button"
              aria-pressed={density === 'comfortable'}
              onClick={() => onChangeDensity('comfortable')}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition-all ${
                density === 'comfortable'
                  ? 'bg-white dark:bg-white/10 text-zinc-900 dark:text-zinc-100 font-semibold shadow-sm'
                  : 'text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
              }`}
              title="Comfortable density: standard relaxed reading spacing"
              aria-label="Comfortable reading density"
            >
              <AlignLeft className="w-3.5 h-3.5" />
              <span>Comfortable</span>
            </button>
          </div>

          <div className="hidden sm:flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400 font-mono">
            <Calendar className="w-3.5 h-3.5 text-zinc-400" />
            <span>Updated {note.last_updated}</span>
          </div>
        </div>
      </div>

      {note.tags && note.tags.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          <Tag className="w-3.5 h-3.5 text-zinc-400 mr-1" />
          {note.tags.map((tag) => (
            <span
              key={tag}
              className="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-100 dark:bg-white/[0.04] text-zinc-600 dark:text-zinc-400 border border-zinc-200 dark:border-white/[0.06]"
            >
              #{tag}
            </span>
          ))}
        </div>
      )}
    </div>
  );
};
