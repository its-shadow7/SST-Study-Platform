import React from 'react';
import { FileText } from 'lucide-react';
import { Note } from '@/types/note';

interface StudioMetadataFormProps {
  note: Note;
  onChange: React.Dispatch<React.SetStateAction<Note>>;
  isEditing?: boolean;
}

export const StudioMetadataForm: React.FC<StudioMetadataFormProps> = ({
  note,
  onChange,
  isEditing = false,
}) => (
  <section className="bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-5 space-y-4 shadow-sm dark:shadow-none">
    <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 border-b border-zinc-100 dark:border-white/[0.06] pb-2">
      <FileText className="w-3.5 h-3.5" />
      <span>Lecture Metadata</span>
    </div>

    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
      <div>
        <label
          htmlFor="studio-note-id"
          className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
        >
          Note ID *
        </label>
        <input
          id="studio-note-id"
          type="text"
          value={note.note_id}
          readOnly={isEditing}
          disabled={isEditing}
          onChange={(e) => onChange((prev) => ({ ...prev, note_id: e.target.value.toLowerCase().trim() }))}
          placeholder="e.g. cml-t5-l02"
          className="w-full text-xs font-mono px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 disabled:opacity-60 disabled:cursor-not-allowed"
        />
      </div>
      <div>
        <label
          htmlFor="studio-term"
          className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
        >
          Academic Term
        </label>
        <input
          id="studio-term"
          type="text"
          value={note.term}
          onChange={(e) => {
            const term = e.target.value;
            const match = term.match(/\d+/);
            onChange((prev) => ({
              ...prev,
              term,
              term_number: match ? Number(match[0]) : undefined,
            }));
          }}
          placeholder="Term 5"
          className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
        />
      </div>
      <div>
        <label
          htmlFor="studio-subject-code"
          className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
        >
          Subject Code
        </label>
        <input
          id="studio-subject-code"
          type="text"
          value={note.subject_code}
          onChange={(e) =>
            onChange((prev) => ({ ...prev, subject_code: e.target.value.toUpperCase().trim() }))
          }
          placeholder="CML"
          className="w-full text-xs font-mono px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
        />
      </div>
    </div>

    <div>
      <label
        htmlFor="studio-topic-title"
        className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
      >
        Topic Title *
      </label>
      <input
        id="studio-topic-title"
        type="text"
        value={note.topic_title}
        onChange={(e) => onChange((prev) => ({ ...prev, topic_title: e.target.value }))}
        placeholder="e.g. 2. Data Preparation, Feature Preprocessing & Leakage Prevention Pipelines"
        className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
      />
    </div>

    <div>
      <label
        htmlFor="studio-summary"
        className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
      >
        Summary / Abstract
      </label>
      <textarea
        id="studio-summary"
        rows={3}
        value={note.summary}
        onChange={(e) => onChange((prev) => ({ ...prev, summary: e.target.value }))}
        placeholder="Detailed introductory summary of this lecture module..."
        className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 resize-y"
      />
    </div>

    <div>
      <label
        htmlFor="studio-tags"
        className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
      >
        Tags (Comma-separated)
      </label>
      <input
        id="studio-tags"
        type="text"
        value={note.tags.join(', ')}
        onChange={(e) =>
          onChange((prev) => ({
            ...prev,
            tags: e.target.value
              .split(',')
              .map((t) => t.trim())
              .filter(Boolean),
          }))
        }
        placeholder="Data Preprocessing, Scikit-Learn, Feature Scaling"
        className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
      />
    </div>

    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <div>
        <label
          htmlFor="studio-learning-objectives"
          className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
        >
          Learning Objectives (One per line)
        </label>
        <textarea
          id="studio-learning-objectives"
          rows={3}
          value={(note.learning_objectives || []).join('\n')}
          onChange={(e) =>
            onChange((prev) => ({
              ...prev,
              learning_objectives: e.target.value
                .split('\n')
                .map((line) => line.trim())
                .filter(Boolean),
            }))
          }
          placeholder="Explain packet switching vs circuit switching"
          className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 resize-y"
        />
      </div>
      <div>
        <label
          htmlFor="studio-key-takeaways"
          className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
        >
          Key Takeaways (One per line)
        </label>
        <textarea
          id="studio-key-takeaways"
          rows={3}
          value={(note.key_takeaways || []).join('\n')}
          onChange={(e) =>
            onChange((prev) => ({
              ...prev,
              key_takeaways: e.target.value
                .split('\n')
                .map((line) => line.trim())
                .filter(Boolean),
            }))
          }
          placeholder="Always fit preprocessing transformers on training folds only"
          className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500 resize-y"
        />
      </div>
    </div>
  </section>
);
