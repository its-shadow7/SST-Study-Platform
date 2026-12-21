import React from 'react';
import { Link } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import { Badge, Card, EmptyState } from '@/shared/ui';
import { Bookmark } from 'lucide-react';

interface LibraryBookmarksTabProps {
  totalBookmarksCount: number;
  bookmarkedNotes: Array<{ note: NoteIndexItem }>;
  onToggleBookmark: (noteId: string) => void;
}

export const LibraryBookmarksTab: React.FC<LibraryBookmarksTabProps> = ({
  totalBookmarksCount,
  bookmarkedNotes,
  onToggleBookmark,
}) => {
  if (bookmarkedNotes.length === 0) {
    return (
      <EmptyState
        icon={<Bookmark className="w-5 h-5" />}
        title={totalBookmarksCount === 0 ? 'No bookmarks yet' : 'No matching bookmarks'}
        description={
          totalBookmarksCount === 0
            ? 'Bookmark lectures inside the Reader to organize quick study references here.'
            : 'Try adjusting your search query.'
        }
      />
    );
  }

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {bookmarkedNotes.map(({ note }) => {
        const termSlug = note.term.toLowerCase().replace(/\s+/g, '-');
        const subjectSlug = (note.subject_code || 'general').toLowerCase();
        return (
          <Card key={note.note_id} interactive className="flex items-start justify-between gap-3">
            <Link
              to={`/term/${termSlug}/${subjectSlug}/${note.note_id}`}
              className="min-w-0 flex-1 space-y-1.5 group"
            >
              <div className="flex items-center gap-2">
                <Badge tone="accent">{note.subject_code}</Badge>
                <span className="text-[11px] font-mono text-[var(--text-muted)]">
                  {note.term}
                </span>
              </div>
              <h2 className="text-sm font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-primary)] transition-colors">
                {note.topic_title}
              </h2>
            </Link>
            <button
              type="button"
              onClick={() => onToggleBookmark(note.note_id)}
              title="Remove bookmark"
              aria-label={`Remove bookmark for ${note.topic_title}`}
              className="p-1.5 rounded-md text-amber-500 hover:bg-[var(--bg-subtle)] transition-colors shrink-0"
            >
              <Bookmark className="w-4 h-4 fill-current" />
            </button>
          </Card>
        );
      })}
    </div>
  );
};
