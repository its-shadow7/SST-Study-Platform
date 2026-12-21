import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import { Badge, Card, EmptyState } from '@/shared/ui';
import { ArrowRight, MessageSquare, Search } from 'lucide-react';

interface DiscussionsPageProps {
  notes: NoteIndexItem[];
}

export const DiscussionsPage: React.FC<DiscussionsPageProps> = ({ notes }) => {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return notes;
    return notes.filter(
      (n) =>
        n.topic_title.toLowerCase().includes(q) ||
        n.subject_code.toLowerCase().includes(q) ||
        n.term.toLowerCase().includes(q)
    );
  }, [notes, query]);

  return (
    <div className="max-w-7xl mx-auto w-full px-3 sm:px-5 py-4 space-y-4">
      <div className="space-y-1.5 border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
          Course Discussions
        </h1>
        <p className="text-sm text-[var(--text-secondary)]">
          Jump into lecture-scoped Q&A threads with Markdown, code blocks, and LaTeX math.
        </p>
      </div>

      <div className="relative max-w-md">
        <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <input
          type="text"
          aria-label="Search lectures for discussions"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search lectures for discussions..."
          className="w-full h-9 pl-8 pr-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-primary)]"
        />
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          icon={<MessageSquare className="w-5 h-5" />}
          title="No matching lecture threads"
          description="Try another search query."
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {filtered.map((note) => {
            const termSlug = note.term.toLowerCase().replace(/\s+/g, '-');
            const subjectSlug = (note.subject_code || 'general').toLowerCase();
            return (
              <Link
                key={note.note_id}
                to={`/term/${termSlug}/${subjectSlug}/${note.note_id}#discussions`}
                className="block group"
              >
                <Card interactive className="flex items-center justify-between gap-4">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                      <Badge tone="accent">{note.subject_code}</Badge>
                      <span className="text-[11px] font-mono text-[var(--text-muted)]">
                        {note.term}
                      </span>
                    </div>
                    <h2 className="text-sm font-medium text-[var(--text-primary)] truncate group-hover:text-[var(--accent-primary)] transition-colors">
                      {note.topic_title}
                    </h2>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs text-[var(--text-secondary)] shrink-0">
                    <MessageSquare className="w-3.5 h-3.5" />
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

export default DiscussionsPage;
