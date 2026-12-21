import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import { Badge, Card, EmptyState } from '@/shared/ui';
import { ArrowRight, CheckSquare, Search } from 'lucide-react';

interface PracticePageProps {
  notes: NoteIndexItem[];
}

export const PracticePage: React.FC<PracticePageProps> = ({ notes }) => {
  const [query, setQuery] = useState('');
  const [subjectFilter, setSubjectFilter] = useState('ALL');

  const subjects = useMemo(() => {
    const set = new Set<string>();
    notes.forEach((n) => {
      if (n.subject_code) set.add(n.subject_code.toUpperCase());
    });
    return ['ALL', ...Array.from(set).sort()];
  }, [notes]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return notes.filter((n) => {
      if (subjectFilter !== 'ALL' && (n.subject_code || '').toUpperCase() !== subjectFilter) {
        return false;
      }
      if (!q) return true;
      return (
        n.topic_title.toLowerCase().includes(q) ||
        n.note_id.toLowerCase().includes(q) ||
        n.term.toLowerCase().includes(q)
      );
    });
  }, [notes, query, subjectFilter]);

  return (
    <div className="max-w-7xl mx-auto w-full px-3 sm:px-5 py-4 space-y-4">
      <div className="space-y-1.5 border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
          Practice Quizzes
        </h1>
        <p className="text-sm text-[var(--text-secondary)]">
          Server-graded topic assessments with step-by-step explanations and retry support.
        </p>
      </div>

      <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            aria-label="Filter quizzes by lecture or term"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter quizzes by lecture or term..."
            className="w-full h-9 pl-8 pr-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-primary)]"
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {subjects.map((subj) => (
            <button
              key={subj}
              type="button"
              aria-pressed={subjectFilter === subj}
              onClick={() => setSubjectFilter(subj)}
              className={`px-2.5 py-1 rounded-md text-xs font-medium transition-colors border ${
                subjectFilter === subj
                  ? 'bg-[var(--accent-subtle)] text-[var(--accent-primary)] border-blue-500/30'
                  : 'bg-[var(--bg-surface)] text-[var(--text-secondary)] border-[var(--border-subtle)] hover:bg-[var(--bg-subtle)]'
              }`}
            >
              {subj === 'ALL' ? 'All Subjects' : subj}
            </button>
          ))}
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          icon={<CheckSquare className="w-5 h-5" />}
          title="No matching practice lectures"
          description="Try clearing your search filter or check back as more lectures are published."
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {filtered.map((note) => {
            const termSlug = note.term.toLowerCase().replace(/\s+/g, '-');
            const subjectSlug = (note.subject_code || 'general').toLowerCase();
            return (
              <Link
                key={note.note_id}
                to={`/term/${termSlug}/${subjectSlug}/${note.note_id}?tab=quiz`}
                className="block group"
              >
                <Card interactive className="h-full flex flex-col justify-between gap-3">
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone="accent">{note.subject_code}</Badge>
                      <span className="text-[11px] font-mono text-[var(--text-muted)]">
                        {note.term}
                      </span>
                    </div>
                    <h2 className="text-sm font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-primary)] transition-colors line-clamp-2">
                      {note.topic_title}
                    </h2>
                  </div>
                  <div className="flex items-center justify-between text-xs text-[var(--text-secondary)] pt-2 border-t border-[var(--border-subtle)]">
                    <span>Start Topic Quiz</span>
                    <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
                  </div>
                </Card>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default PracticePage;
