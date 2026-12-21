import React, { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { NoteIndexItem } from '@/types/note';
import { useAuth } from '@/context/AuthContext';
import { useBookmarks } from '@/context/BookmarkContext';
import { fetchAnnotations } from '@/features/annotations/annotationsService';
import { getRecentLectures } from '@/shared/lib/recentLectures';
import { Badge, Button, Card, EmptyState, Skeleton } from '@/shared/ui';
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Bookmark,
  CheckSquare,
  Clock,
  Highlighter,
  Library,
  MessageSquare,
  RotateCcw,
} from 'lucide-react';

interface HomePageProps {
  notes: NoteIndexItem[];
}

function buildLecturePath(note: Pick<NoteIndexItem, 'term' | 'subject_code' | 'note_id'>): string {
  const termSlug = note.term.toLowerCase().replace(/\s+/g, '-');
  const subjectSlug = (note.subject_code || 'general').toLowerCase();
  return `/term/${termSlug}/${subjectSlug}/${note.note_id}`;
}

export const HomePage: React.FC<HomePageProps> = ({ notes }) => {
  const { user } = useAuth();
  const { bookmarks } = useBookmarks();

  const recentHighlightsQuery = useQuery({
    queryKey: [user?.user_id || 'anon', 'recent-highlights'],
    queryFn: () => fetchAnnotations({ limit: 4, sort: 'newest' }),
    enabled: Boolean(user?.user_id),
  });
  const recentHighlights = recentHighlightsQuery.data?.items || [];

  const recentLectures = useMemo(
    () => getRecentLectures(user?.user_id),
    [user?.user_id]
  );

  const noteById = useMemo(() => {
    const map = new Map<string, NoteIndexItem>();
    notes.forEach((n) => map.set(n.note_id, n));
    return map;
  }, [notes]);

  const currentTermLabel = `Term ${user?.active_term || 1}`;
  const currentTermNotes = useMemo(
    () => notes.filter((n) => n.term.toLowerCase() === currentTermLabel.toLowerCase()),
    [notes, currentTermLabel]
  );

  const currentSubjects = useMemo(() => {
    const counts = new Map<string, { code: string; count: number; firstNote: NoteIndexItem }>();
    currentTermNotes.forEach((n) => {
      const code = (n.subject_code || 'GEN').toUpperCase();
      const existing = counts.get(code);
      if (existing) {
        existing.count += 1;
      } else {
        counts.set(code, { code, count: 1, firstNote: n });
      }
    });
    return Array.from(counts.values());
  }, [currentTermNotes]);

  const recentResolved = useMemo(
    () =>
      recentLectures
        .map((entry) => noteById.get(entry.note_id) || entry)
        .slice(0, 4),
    [recentLectures, noteById]
  );

  const bookmarkedNotes = useMemo(
    () =>
      bookmarks
        .map((b) => noteById.get(b.note_id))
        .filter((n): n is NoteIndexItem => Boolean(n))
        .slice(0, 4),
    [bookmarks, noteById]
  );

  const shortcuts = [
    {
      to: '/courses',
      title: 'Courses',
      description: 'Browse terms, subjects, and published lectures.',
      icon: BookOpen,
    },
    {
      to: '/practice',
      title: 'Practice',
      description: 'Take server-graded topic quizzes with explanations.',
      icon: CheckSquare,
    },
    {
      to: '/library',
      title: 'Library',
      description: 'Access your saved bookmarks, highlights, and notes.',
      icon: Library,
    },
    {
      to: '/discussions',
      title: 'Discussions',
      description: 'Join peer Q&A threads attached to each lecture.',
      icon: MessageSquare,
    },
  ];

  return (
    <div className="max-w-7xl mx-auto w-full px-3 sm:px-5 py-4 space-y-5">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-[var(--border-subtle)] pb-6">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2">
            <Badge tone="accent">{currentTermLabel}</Badge>
            <span className="text-xs text-[var(--text-muted)] font-mono">
              {notes.length} accessible lecture{notes.length === 1 ? '' : 's'}
            </span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-[var(--text-primary)]">
            Welcome back{user?.display_name ? `, ${user.display_name.split(' ')[0]}` : ''}
          </h1>
          <p className="text-sm text-[var(--text-secondary)]">
            Pick up where you left off or jump straight into your active coursework.
          </p>
        </div>

        <Link
          to="/courses"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent-primary)] hover:underline"
        >
          <span>Browse all courses</span>
          <ArrowRight className="w-3.5 h-3.5" />
        </Link>
      </div>

      {/* Continue Learning & Recently Opened */}
      <section className="space-y-3" aria-labelledby="recent-heading">
        <div className="flex items-center justify-between">
          <h2 id="recent-heading" className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
            <Clock className="w-4 h-4 text-[var(--text-muted)]" />
            <span>Continue Learning</span>
          </h2>
        </div>

        {recentResolved.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {recentResolved.map((item) => (
              <Link key={item.note_id} to={buildLecturePath(item)} className="block group">
                <Card interactive className="h-full flex items-center justify-between gap-4">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                      <Badge>{item.subject_code}</Badge>
                      <span className="text-[11px] font-mono text-[var(--text-muted)]">
                        {item.term}
                      </span>
                    </div>
                    <h3 className="text-sm font-medium text-[var(--text-primary)] truncate group-hover:text-[var(--accent-primary)] transition-colors">
                      {item.topic_title}
                    </h3>
                  </div>
                  <ArrowRight className="w-4 h-4 text-[var(--text-muted)] group-hover:text-[var(--accent-primary)] shrink-0" />
                </Card>
              </Link>
            ))}
          </div>
        ) : (
          <EmptyState
            icon={<BookOpen className="w-5 h-5" />}
            title="No recently opened lectures yet"
            description="Open any lecture from Courses to keep a quick shortcut here."
            action={
              <Link
                to="/courses"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium transition-colors"
              >
                <span>Open Courses</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            }
          />
        )}
      </section>

      {/* Current Term Courses */}
      <section className="space-y-3" aria-labelledby="current-courses-heading">
        <div className="flex items-center justify-between">
          <h2 id="current-courses-heading" className="text-sm font-semibold text-[var(--text-primary)]">
            {currentTermLabel} Subjects
          </h2>
          <Link to="/courses" className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
            View curriculum
          </Link>
        </div>

        {currentSubjects.length > 0 ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {currentSubjects.map((sub) => (
              <Link
                key={sub.code}
                to={buildLecturePath(sub.firstNote)}
                className="block group"
              >
                <Card interactive className="space-y-2">
                  <div className="flex items-center justify-between">
                    <Badge tone="accent">{sub.code}</Badge>
                    <span className="text-xs font-mono text-[var(--text-muted)]">
                      {sub.count} lecture{sub.count === 1 ? '' : 's'}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--text-secondary)] line-clamp-2">
                    Start with: {sub.firstNote.topic_title}
                  </p>
                </Card>
              </Link>
            ))}
          </div>
        ) : (
          <Card>
            <p className="text-xs text-[var(--text-secondary)]">
              No published lectures found for {currentTermLabel} yet. Explore available terms in{' '}
              <Link to="/courses" className="text-[var(--accent-primary)] hover:underline">
                Courses
              </Link>
              .
            </p>
          </Card>
        )}
      </section>

      {/* Recent Highlights */}
      <section className="space-y-3" aria-labelledby="recent-highlights-heading">
        <div className="flex items-center justify-between">
          <h2 id="recent-highlights-heading" className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
            <Highlighter className="w-4 h-4 text-[var(--text-muted)]" />
            <span>Recent Highlights</span>
          </h2>
          <Link to="/library" className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
            View all in Library
          </Link>
        </div>

        {recentHighlightsQuery.isLoading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3" aria-busy="true" aria-label="Loading recent highlights">
            <Skeleton className="h-24 w-full" rounded="lg" />
            <Skeleton className="h-24 w-full" rounded="lg" />
          </div>
        ) : recentHighlightsQuery.isError ? (
          <Card role="alert" className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs text-rose-700 dark:text-rose-300">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>Could not load your recent highlights.</span>
            </div>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void recentHighlightsQuery.refetch()}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Retry</span>
            </Button>
          </Card>
        ) : recentHighlights.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {recentHighlights.map((ann) => {
              const matchedNote = noteById.get(ann.lecture_id);
              const targetUrl = matchedNote
                ? `${buildLecturePath(matchedNote)}?annotationId=${encodeURIComponent(ann.id)}`
                : `/read/${encodeURIComponent(ann.lecture_id)}?annotationId=${encodeURIComponent(ann.id)}`;
              return (
                <Link key={ann.id} to={targetUrl} className="block group">
                  <Card interactive className="h-full space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone="accent">{matchedNote?.subject_code || ann.lecture_id}</Badge>
                      {ann.status === 'detached' && <Badge tone="warning">Detached</Badge>}
                    </div>
                    <p className="text-xs text-[var(--text-primary)] line-clamp-2">
                      &ldquo;{ann.selected_text}&rdquo;
                    </p>
                    {ann.note && (
                      <p className="text-[11px] text-[var(--text-secondary)] line-clamp-1">
                        {ann.note}
                      </p>
                    )}
                  </Card>
                </Link>
              );
            })}
          </div>
        ) : (
          <Card>
            <p className="text-xs text-[var(--text-secondary)]">
              Highlight passages inside HTML lectures to see your recent study notes here.
            </p>
          </Card>
        )}
      </section>

      {/* Bookmarks & Quick Shortcuts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <section className="space-y-3" aria-labelledby="saved-bookmarks-heading">
          <div className="flex items-center justify-between">
            <h2 id="saved-bookmarks-heading" className="text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2">
              <Bookmark className="w-4 h-4 text-[var(--text-muted)]" />
              <span>Saved Bookmarks</span>
            </h2>
            <Link to="/library" className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
              Open Library
            </Link>
          </div>

          {bookmarkedNotes.length > 0 ? (
            <div className="space-y-2">
              {bookmarkedNotes.map((note) => (
                <Link key={note.note_id} to={buildLecturePath(note)} className="block group">
                  <Card interactive padding="sm" className="flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-[var(--text-primary)] truncate group-hover:text-[var(--accent-primary)]">
                        {note.topic_title}
                      </div>
                      <div className="text-[11px] font-mono text-[var(--text-muted)]">
                        {note.term} · {note.subject_code}
                      </div>
                    </div>
                    <ArrowRight className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
                  </Card>
                </Link>
              ))}
            </div>
          ) : (
            <Card>
              <p className="text-xs text-[var(--text-secondary)]">
                Bookmark lectures inside the Reader to pin them to your Library.
              </p>
            </Card>
          )}
        </section>

        <section className="space-y-3" aria-labelledby="shortcuts-heading">
          <h2 id="shortcuts-heading" className="text-sm font-semibold text-[var(--text-primary)]">
            Study Shortcuts
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            {shortcuts.map(({ to, title, description, icon: Icon }) => (
              <Link key={to} to={to} className="block group">
                <Card interactive padding="sm" className="h-full space-y-1.5">
                  <div className="flex items-center gap-2 text-xs font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-primary)]">
                    <Icon className="w-3.5 h-3.5" />
                    <span>{title}</span>
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                    {description}
                  </p>
                </Card>
              </Link>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
};

export default HomePage;
