import React from 'react';
import { Note, NoteIndexItem } from '@/types/note';
import { ArrowLeft, ArrowRight } from 'lucide-react';

interface LecturePaginationProps {
  notesIndex: NoteIndexItem[];
  currentNote: Note;
  onNavigate: (path: string) => void;
}

export const LecturePagination: React.FC<LecturePaginationProps> = ({
  notesIndex,
  currentNote,
  onNavigate,
}) => {
  const siblingNotes = notesIndex.filter(
    (n) =>
      n.term.toLowerCase() === currentNote.term.toLowerCase() &&
      n.subject_code.toLowerCase() === currentNote.subject_code.toLowerCase()
  );
  const idx = siblingNotes.findIndex((n) => n.note_id === currentNote.note_id);
  const prevNote = idx > 0 ? siblingNotes[idx - 1] : null;
  const nextNote = idx >= 0 && idx < siblingNotes.length - 1 ? siblingNotes[idx + 1] : null;

  if (!prevNote && !nextNote) return null;

  const toPath = (n: NoteIndexItem) =>
    `/term/${n.term.toLowerCase().replace(/\s+/g, '-')}/${n.subject_code.toLowerCase()}/${n.note_id}`;

  return (
    <nav
      aria-label="Lecture pagination"
      className="pt-6 mt-6 border-t border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 gap-3"
    >
      {prevNote ? (
        <button
          type="button"
          onClick={() => onNavigate(toPath(prevNote))}
          className="flex items-center gap-3 p-3.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] text-left transition-colors"
        >
          <ArrowLeft className="w-4 h-4 text-[var(--text-muted)] shrink-0" />
          <div className="min-w-0">
            <div className="text-[11px] font-mono text-[var(--text-muted)]">Previous</div>
            <div className="text-xs font-medium text-[var(--text-primary)] truncate">
              {prevNote.topic_title}
            </div>
          </div>
        </button>
      ) : (
        <div />
      )}
      {nextNote && (
        <button
          type="button"
          onClick={() => onNavigate(toPath(nextNote))}
          className="flex items-center justify-end gap-3 p-3.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] text-right transition-colors"
        >
          <div className="min-w-0">
            <div className="text-[11px] font-mono text-[var(--text-muted)]">Next</div>
            <div className="text-xs font-medium text-[var(--text-primary)] truncate">
              {nextNote.topic_title}
            </div>
          </div>
          <ArrowRight className="w-4 h-4 text-[var(--text-muted)] shrink-0" />
        </button>
      )}
    </nav>
  );
};
