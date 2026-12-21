import React from 'react';
import { BookOpen, ChevronDown, ChevronUp, Plus, Trash2 } from 'lucide-react';
import { Note, NoteSection } from '@/types/note';

interface StudioSectionsEditorProps {
  sections: NoteSection[];
  activeSectionIdx: number;
  onSelectSection: (idx: number) => void;
  onAddSection: () => void;
  onRemoveSection: (idx: number) => void;
  onMoveSection: (idx: number, direction: 'up' | 'down') => void;
  onUpdateNote: React.Dispatch<React.SetStateAction<Note>>;
}

export const StudioSectionsEditor: React.FC<StudioSectionsEditorProps> = ({
  sections,
  activeSectionIdx,
  onSelectSection,
  onAddSection,
  onRemoveSection,
  onMoveSection,
  onUpdateNote,
}) => {
  const activeSection = sections[activeSectionIdx];

  const updateActiveSection = (patch: Partial<NoteSection>) => {
    onUpdateNote((prev) => {
      const updated = prev.sections.map((sec, idx) =>
        idx === activeSectionIdx ? { ...sec, ...patch } : sec
      );
      return { ...prev, sections: updated };
    });
  };

  return (
    <section className="bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-5 space-y-4 shadow-sm dark:shadow-none">
      <div className="flex items-center justify-between border-b border-zinc-100 dark:border-white/[0.06] pb-2">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
          <BookOpen className="w-3.5 h-3.5" />
          <span>Lecture Sections ({sections.length})</span>
        </div>
        <button
          type="button"
          onClick={onAddSection}
          className="flex items-center gap-1 text-xs text-blue-600 dark:text-blue-400 hover:text-blue-700 dark:hover:text-blue-300 font-medium py-1 px-2.5 rounded-lg border border-blue-500/20 bg-blue-500/10 transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
          <span>Add Section</span>
        </button>
      </div>

      <div className="flex gap-1.5 overflow-x-auto pb-1 text-xs">
        {sections.map((sec, idx) => (
          <button
            type="button"
            key={sec.section_id || idx}
            onClick={() => onSelectSection(idx)}
            className={`px-3 py-1.5 rounded-lg border font-medium whitespace-nowrap transition-colors ${
              activeSectionIdx === idx
                ? 'bg-blue-600 text-white border-blue-600'
                : 'bg-zinc-50 dark:bg-white/[0.02] border-zinc-200 dark:border-white/10 text-zinc-600 dark:text-zinc-400 hover:bg-zinc-100 dark:hover:bg-white/5'
            }`}
          >
            {idx + 1}.{' '}
            {sec.heading
              ? sec.heading.length > 20
                ? `${sec.heading.slice(0, 20)}...`
                : sec.heading
              : 'Untitled'}
          </button>
        ))}
      </div>

      {activeSection && (
        <div className="space-y-4 pt-1">
          <div className="flex items-center justify-between gap-2">
            <input
              id="studio-section-heading"
              aria-label="Section Heading"
              type="text"
              value={activeSection.heading}
              onChange={(e) => updateActiveSection({ heading: e.target.value })}
              placeholder="Section Heading"
              className="flex-1 text-xs font-semibold px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
            />
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label="Move section up"
                onClick={() => onMoveSection(activeSectionIdx, 'up')}
                disabled={activeSectionIdx === 0}
                className="p-1.5 rounded-lg border border-zinc-200 dark:border-white/10 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200 disabled:opacity-30"
                title="Move Up"
              >
                <ChevronUp className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                aria-label="Move section down"
                onClick={() => onMoveSection(activeSectionIdx, 'down')}
                disabled={activeSectionIdx === sections.length - 1}
                className="p-1.5 rounded-lg border border-zinc-200 dark:border-white/10 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200 disabled:opacity-30"
                title="Move Down"
              >
                <ChevronDown className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                aria-label="Remove section"
                onClick={() => onRemoveSection(activeSectionIdx)}
                className="p-1.5 rounded-lg text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/20 border border-zinc-200 dark:border-white/10"
                title="Remove Section"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-1">
              <label
                htmlFor="studio-section-body"
                className="text-xs font-medium text-zinc-700 dark:text-zinc-300"
              >
                Body (Markdown, Tables, Code & LaTeX Math)
              </label>
              <span className="text-[11px] text-zinc-500 font-mono">
                Inline $x$, block $$x$$
              </span>
            </div>
            <textarea
              id="studio-section-body"
              rows={12}
              value={activeSection.body}
              onChange={(e) => updateActiveSection({ body: e.target.value })}
              placeholder="Write markdown here. GFM tables, code blocks, and KaTeX math formulas are rendered live on the right..."
              className="w-full text-xs font-mono leading-relaxed p-3 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 resize-y"
            />
          </div>

          <div>
            <label
              htmlFor="studio-section-citations"
              className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
            >
              Citations / References (One per line)
            </label>
            <textarea
              id="studio-section-citations"
              rows={2}
              value={activeSection.citations.join('\n')}
              onChange={(e) =>
                updateActiveSection({
                  citations: e.target.value
                    .split('\n')
                    .map((c) => c.trim())
                    .filter(Boolean),
                })
              }
              placeholder="e.g. Mitchell, T. M. (1997). Machine Learning."
              className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 resize-y"
            />
          </div>
        </div>
      )}
    </section>
  );
};
