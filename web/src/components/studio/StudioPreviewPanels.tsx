import React from 'react';
import { Check, Copy, Tag, UploadCloud } from 'lucide-react';
import { Note } from '@/types/note';
import { MarkdownViewer } from '@/components/MarkdownViewer';
import { QuizSection } from '@/components/QuizSection';

export const StudioSplitPreview: React.FC<{
  note: Note;
  activeSectionIdx: number;
  questionsCount: number;
}> = ({ note, activeSectionIdx, questionsCount }) => (
  <div className="hidden lg:flex w-1/2 flex-col overflow-y-auto p-4 sm:p-6 space-y-6 bg-zinc-50/50 dark:bg-[#09090b]">
    <div className="flex items-center justify-between border-b border-zinc-200 dark:border-white/[0.08] pb-3 text-xs">
      <span className="font-semibold text-zinc-700 dark:text-zinc-300">Live Preview</span>
      <span className="text-zinc-500 dark:text-zinc-400 font-mono">
        {note.sections.length} sections &bull; {questionsCount} quiz questions
      </span>
    </div>

    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs">
        <span className="px-2 py-0.5 rounded font-mono font-bold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20">
          {note.subject_code || 'SUBJ'}
        </span>
        <span className="px-2 py-0.5 rounded bg-zinc-100 dark:bg-white/5 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-white/10 font-mono">
          {note.term || 'Term'}
        </span>
      </div>
      <h2 className="text-xl font-bold tracking-tight text-zinc-900 dark:text-zinc-100">
        {note.topic_title || 'Untitled Lecture Note'}
      </h2>
      {note.summary && (
        <p className="text-xs text-zinc-600 dark:text-zinc-400 leading-relaxed bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.06] rounded-lg p-3">
          {note.summary}
        </p>
      )}
    </div>

    {note.sections[activeSectionIdx] && (
      <div className="bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-5 space-y-3 shadow-sm dark:shadow-none">
        <div className="flex items-center gap-2 border-b border-zinc-100 dark:border-white/[0.06] pb-2">
          <span className="text-xs font-mono text-blue-600 dark:text-blue-400 bg-blue-500/10 px-2 py-0.5 rounded border border-blue-500/20">
            {String(activeSectionIdx + 1).padStart(2, '0')}
          </span>
          <h3 className="text-base font-bold text-zinc-900 dark:text-zinc-100">
            {note.sections[activeSectionIdx].heading || 'Untitled Section'}
          </h3>
        </div>
        <div className="w-full">
          <MarkdownViewer content={note.sections[activeSectionIdx].body} isCompact={true} />
        </div>
        {note.sections[activeSectionIdx].citations &&
          note.sections[activeSectionIdx].citations.length > 0 && (
            <div className="mt-3 pt-2 border-t border-zinc-100 dark:border-white/[0.04] text-xs text-zinc-500">
              <span className="font-semibold text-zinc-700 dark:text-zinc-400 mr-2">Citations:</span>
              {note.sections[activeSectionIdx].citations.join('; ')}
            </div>
          )}
      </div>
    )}

    {questionsCount > 0 && note.quiz && (
      <div className="bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-5 space-y-3 shadow-sm dark:shadow-none">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
          Quiz Preview
        </h3>
        <div className="pointer-events-none opacity-90">
          <QuizSection quiz={note.quiz as any} />
        </div>
      </div>
    )}
  </div>
);

export const StudioFullPreview: React.FC<{ note: Note; questionsCount: number }> = ({
  note,
  questionsCount,
}) => (
  <div className="flex-1 overflow-y-auto p-4 sm:p-8 max-w-4xl mx-auto w-full space-y-8">
    <div className="space-y-4 border-b border-zinc-200 dark:border-white/[0.08] pb-6">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="px-2.5 py-0.5 rounded-md font-mono font-bold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20">
          {note.subject_code}
        </span>
        <span className="px-2.5 py-0.5 rounded-md bg-zinc-100 dark:bg-white/5 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-white/10 font-mono">
          {note.term}
        </span>
        <span className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-md bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-medium">
          <Check className="w-3.5 h-3.5" />
          <span>{note.approval_status === 'approved' ? 'Published' : 'Draft'}</span>
        </span>
      </div>

      <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-zinc-900 dark:text-zinc-100">
        {note.topic_title || 'Untitled Lecture Note'}
      </h1>

      {note.summary && (
        <p className="text-sm text-zinc-700 dark:text-zinc-300 leading-relaxed bg-zinc-50 dark:bg-white/[0.02] border border-zinc-200 dark:border-white/[0.06] rounded-xl p-4 shadow-sm dark:shadow-none">
          {note.summary}
        </p>
      )}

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

    <div className="space-y-10">
      {note.sections.map((section, idx) => (
        <section key={section.section_id || idx} className="pt-2">
          <h2 className="text-xl sm:text-2xl font-bold tracking-tight text-zinc-900 dark:text-zinc-100 mb-4 pb-2 border-b border-zinc-200 dark:border-white/[0.08] flex items-center gap-3">
            <span className="text-xs font-mono text-blue-600 dark:text-blue-400 bg-blue-500/10 px-2 py-0.5 rounded border border-blue-500/20">
              {String(idx + 1).padStart(2, '0')}
            </span>
            <span>{section.heading}</span>
          </h2>

          <MarkdownViewer content={section.body} isCompact={false} />

          {section.citations && section.citations.length > 0 && (
            <div className="mt-4 pt-3 border-t border-zinc-200 dark:border-white/[0.04] text-xs text-zinc-500">
              <span className="font-semibold text-zinc-700 dark:text-zinc-400 mr-2">Citations:</span>
              {section.citations.join('; ')}
            </div>
          )}
        </section>
      ))}
    </div>

    {note.quiz && questionsCount > 0 && (
      <div className="pt-8 border-t border-zinc-200 dark:border-white/[0.08]">
        <h2 className="text-xl font-bold mb-4 text-zinc-900 dark:text-zinc-100">
          Comprehension Quiz
        </h2>
        <QuizSection quiz={note.quiz as any} />
      </div>
    )}
  </div>
);

export const StudioJsonPanel: React.FC<{
  rawJsonText: string;
  copiedJson: boolean;
  onChangeJson: (text: string) => void;
  onCopy: () => void;
  onImport: () => void;
}> = ({ rawJsonText, copiedJson, onChangeJson, onCopy, onImport }) => (
  <div className="flex-1 flex flex-col p-4 sm:p-6 space-y-4 max-w-5xl mx-auto w-full overflow-hidden">
    <div className="flex items-center justify-between gap-4 shrink-0">
      <div>
        <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">Note Document JSON</h3>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          Direct raw JSON document format compatible with MongoDB Atlas.
        </p>
      </div>
      <div className="flex items-center gap-2">
        <button
          onClick={onCopy}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.03] hover:bg-zinc-100 dark:hover:bg-white/[0.08] text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors"
        >
          {copiedJson ? (
            <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
          ) : (
            <Copy className="w-3.5 h-3.5" />
          )}
          <span>{copiedJson ? 'Copied' : 'Copy JSON'}</span>
        </button>
        <button
          onClick={onImport}
          className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium transition-colors"
        >
          <UploadCloud className="w-3.5 h-3.5" />
          <span>Import JSON</span>
        </button>
      </div>
    </div>

    <textarea
      value={rawJsonText}
      onChange={(e) => onChangeJson(e.target.value)}
      className="flex-1 font-mono text-xs p-4 rounded-xl bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 leading-relaxed resize-none"
    />
  </div>
);
