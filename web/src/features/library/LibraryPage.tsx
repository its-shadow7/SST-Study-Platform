import React, { useMemo, useRef } from 'react';
import { Link } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import { useAuth } from '@/context/AuthContext';
import { useBookmarks } from '@/context/BookmarkContext';
import { useDialogFocusTrap } from '@/shared/hooks/useDialogFocusTrap';
import { HighlightColor } from '@/features/annotations/annotationsService';
import { Button, Card, EmptyState, Skeleton } from '@/shared/ui';
import {
  AlertTriangle,
  ArrowRight,
  Bookmark,
  FolderOpen,
  Highlighter,
  RotateCcw,
  Search,
  StickyNote,
} from 'lucide-react';
import { LibraryTab, useLibraryAnnotations } from './useLibraryAnnotations';
import { AnnotationCard } from './AnnotationCard';
import { LibraryBookmarksTab } from './LibraryBookmarksTab';
import { LibraryCollectionsTab } from './LibraryCollectionsTab';

interface LibraryPageProps {
  notes: NoteIndexItem[];
}

export const LibraryPage: React.FC<LibraryPageProps> = ({ notes }) => {
  const { user } = useAuth();
  const { bookmarks, toggleBookmark } = useBookmarks();
  const confirmDialogRef = useRef<HTMLDivElement | null>(null);

  const {
    activeTab,
    setActiveTab,
    searchQuery,
    setSearchQuery,
    lectureFilter,
    setLectureFilter,
    colorFilter,
    setColorFilter,
    tagFilter,
    setTagFilter,
    collectionFilter,
    setCollectionFilter,
    statusFilter,
    setStatusFilter,
    sortOrder,
    setSortOrder,
    offset,
    setOffset,
    cursorStack,
    fallbackOffset,
    knownTotal,
    editingId,
    setEditingId,
    pendingDelete,
    setPendingDelete,
    annotationsQuery,
    collectionsQuery,
    collections,
    collectionMap,
    updateMutation,
    deleteMutation,
    createCollectionMutation,
    deleteCollectionMutation,
    goPrevPage,
    goNextPage,
  } = useLibraryAnnotations(user?.user_id);

  const noteById = useMemo(() => {
    const map = new Map<string, NoteIndexItem>();
    notes.forEach((n) => map.set(n.note_id, n));
    return map;
  }, [notes]);

  const isDeletePending = deleteMutation.isPending || deleteCollectionMutation.isPending;

  useDialogFocusTrap({
    isOpen: Boolean(pendingDelete),
    onClose: () => setPendingDelete(null),
    disabled: isDeletePending,
    containerRef: confirmDialogRef,
  });

  const bookmarkedNotes = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return bookmarks
      .map((b) => ({ bookmark: b, note: noteById.get(b.note_id) }))
      .filter((item): item is { bookmark: (typeof bookmarks)[number]; note: NoteIndexItem } =>
        Boolean(item.note)
      )
      .filter(({ note }) => {
        if (!q) return true;
        return (
          note.topic_title.toLowerCase().includes(q) ||
          note.subject_code.toLowerCase().includes(q) ||
          note.term.toLowerCase().includes(q)
        );
      });
  }, [bookmarks, noteById, searchQuery]);

  const tabs: { id: LibraryTab; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
    { id: 'highlights', label: 'Highlights', icon: Highlighter },
    { id: 'notes', label: 'Notes', icon: StickyNote },
    { id: 'bookmarks', label: `Bookmarks (${bookmarks.length})`, icon: Bookmark },
    { id: 'collections', label: `Collections (${collections.length})`, icon: FolderOpen },
  ];

  const items = annotationsQuery.data?.items || [];
  const rawTotal = annotationsQuery.data?.total;
  const totalCount = typeof rawTotal === 'number' ? rawTotal : knownTotal;
  const hasMore = annotationsQuery.data?.has_more || false;

  return (
    <div className="max-w-7xl mx-auto w-full px-3 sm:px-5 py-4 space-y-4">
      <div className="space-y-1.5 border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
          Personal Library
        </h1>
        <p className="text-sm text-[var(--text-secondary)]">
          Search and organize your highlights, attached notes, bookmarks, and study collections.
        </p>
      </div>

      {/* Tabs + Search */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Library sections"
          className="inline-flex flex-wrap items-center gap-1 p-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)]"
        >
          {tabs.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={activeTab === id}
              onClick={() => {
                setActiveTab(id);
                setOffset(0);
              }}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                activeTab === id
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{label}</span>
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-72">
          <label htmlFor="library-search-input" className="sr-only">
            Search highlights, notes, or bookmarks
          </label>
          <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            id="library-search-input"
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search highlights, notes, or bookmarks..."
            className="w-full h-9 pl-8 pr-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-primary)]"
          />
        </div>
      </div>

      {/* Filters for Highlights / Notes */}
      {(activeTab === 'highlights' || activeTab === 'notes') && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
          <select
            aria-label="Filter by lecture"
            value={lectureFilter}
            onChange={(e) => {
              setLectureFilter(e.target.value);
              setOffset(0);
            }}
            className="h-8 px-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
          >
            <option value="">All Lectures</option>
            {notes.map((n) => (
              <option key={n.note_id} value={n.note_id}>
                {n.subject_code}: {n.topic_title.slice(0, 28)}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by color"
            value={colorFilter}
            onChange={(e) => {
              setColorFilter(e.target.value as '' | HighlightColor);
              setOffset(0);
            }}
            className="h-8 px-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
          >
            <option value="">All Colors</option>
            <option value="yellow">Yellow</option>
            <option value="blue">Blue</option>
            <option value="green">Green</option>
            <option value="pink">Pink</option>
          </select>

          <select
            aria-label="Filter by collection"
            value={collectionFilter}
            onChange={(e) => {
              setCollectionFilter(e.target.value);
              setOffset(0);
            }}
            className="h-8 px-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
          >
            <option value="">All Collections</option>
            {collections.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as '' | 'anchored' | 'detached');
              setOffset(0);
            }}
            className="h-8 px-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
          >
            <option value="">All Statuses</option>
            <option value="anchored">Anchored</option>
            <option value="detached">Detached</option>
          </select>

          <input
            type="text"
            aria-label="Filter by tag"
            value={tagFilter}
            onChange={(e) => setTagFilter(e.target.value)}
            placeholder="Tag filter..."
            className="h-8 px-2.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
          />

          <select
            aria-label="Sort annotations"
            value={sortOrder}
            onChange={(e) => {
              setSortOrder(e.target.value as 'newest' | 'oldest');
              setOffset(0);
            }}
            className="h-8 px-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)]"
          >
            <option value="newest">Newest First</option>
            <option value="oldest">Oldest First</option>
          </select>
        </div>
      )}

      {/* Highlights & Notes Content */}
      {(activeTab === 'highlights' || activeTab === 'notes') && (
        <>
          {annotationsQuery.isLoading ? (
            <div className="space-y-3">
              <Skeleton className="h-28 w-full" rounded="lg" />
              <Skeleton className="h-28 w-full" rounded="lg" />
            </div>
          ) : annotationsQuery.isError ? (
            <Card className="p-8 text-center space-y-3" role="alert">
              <div className="w-10 h-10 rounded-lg bg-rose-500/10 border border-rose-500/20 flex items-center justify-center mx-auto text-rose-600 dark:text-rose-400">
                <AlertTriangle className="w-5 h-5" />
              </div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                Unable to load annotations
              </h2>
              <p className="text-xs text-[var(--text-secondary)] max-w-md mx-auto">
                Could not fetch your saved highlights and notes. Check your connection and try again.
              </p>
              <Button size="sm" variant="secondary" onClick={() => void annotationsQuery.refetch()}>
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Retry</span>
              </Button>
            </Card>
          ) : items.length === 0 ? (
            <EmptyState
              icon={
                activeTab === 'notes' ? (
                  <StickyNote className="w-5 h-5" />
                ) : (
                  <Highlighter className="w-5 h-5" />
                )
              }
              title={activeTab === 'notes' ? 'No annotation notes match' : 'No highlights match'}
              description="Highlight passages inside HTML lectures to save them here, or adjust your active filters."
              action={
                <Link
                  to="/courses"
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium"
                >
                  <span>Browse Courses</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </Link>
              }
            />
          ) : (
            <div className="space-y-3">
              {items.map((ann) => (
                <AnnotationCard
                  key={ann.id}
                  annotation={ann}
                  noteMeta={noteById.get(ann.lecture_id)}
                  collections={collections}
                  collectionMap={collectionMap}
                  isEditing={editingId === ann.id}
                  onStartEdit={(target) => setEditingId(target.id)}
                  onCancelEdit={() => setEditingId(null)}
                  onUpdate={(id, updates) => updateMutation.mutate({ id, updates })}
                  onRequestDelete={(target) =>
                    setPendingDelete({
                      kind: 'annotation',
                      id: target.id,
                      label: target.selected_text.slice(0, 80),
                    })
                  }
                />
              ))}

              <div className="flex items-center justify-between pt-2 text-xs text-[var(--text-secondary)]">
                <span>
                  Showing {offset + 1}–{offset + items.length}
                  {totalCount !== null ? ` of ${totalCount}` : ''}
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={cursorStack.length <= 1 && fallbackOffset === 0}
                    onClick={goPrevPage}
                  >
                    Previous
                  </Button>
                  <Button size="sm" variant="secondary" disabled={!hasMore} onClick={goNextPage}>
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </>
      )}

      {/* Bookmarks Tab */}
      {activeTab === 'bookmarks' && (
        <LibraryBookmarksTab
          totalBookmarksCount={bookmarks.length}
          bookmarkedNotes={bookmarkedNotes}
          onToggleBookmark={toggleBookmark}
        />
      )}

      {/* Collections Tab */}
      {activeTab === 'collections' && (
        <LibraryCollectionsTab
          collections={collections}
          isLoading={collectionsQuery.isLoading}
          isError={collectionsQuery.isError}
          onRetry={() => void collectionsQuery.refetch()}
          isCreating={createCollectionMutation.isPending}
          onCreateCollection={(name, description, onSuccess) =>
            createCollectionMutation.mutate({ name, description }, { onSuccess })
          }
          onSelectCollection={(id) => {
            setCollectionFilter(id);
            setActiveTab('highlights');
            setOffset(0);
          }}
          onRequestDelete={(col) =>
            setPendingDelete({
              kind: 'collection',
              id: col.id,
              label: col.name,
            })
          }
        />
      )}

      {/* Permanent deletion confirmation dialog */}
      {pendingDelete && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="library-delete-confirm-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => !isDeletePending && setPendingDelete(null)}
          />
          <div
            ref={confirmDialogRef}
            className="relative z-10 w-full max-w-md rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-5 shadow-2xl space-y-4"
          >
            <h2
              id="library-delete-confirm-title"
              className="text-sm font-semibold text-[var(--text-primary)]"
            >
              {pendingDelete.kind === 'collection'
                ? 'Delete Collection?'
                : 'Delete Annotation?'}
            </h2>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              {pendingDelete.kind === 'collection'
                ? `Permanently delete collection "${pendingDelete.label}"? Saved highlights inside it will remain in your library.`
                : `Permanently delete this highlight ("${pendingDelete.label}") and any attached note? This cannot be undone.`}
            </p>
            <div className="flex items-center justify-end gap-2">
              <Button
                size="sm"
                variant="secondary"
                disabled={isDeletePending}
                onClick={() => setPendingDelete(null)}
              >
                Cancel
              </Button>
              <Button
                size="sm"
                variant="primary"
                disabled={isDeletePending}
                onClick={() => {
                  if (pendingDelete.kind === 'collection') {
                    deleteCollectionMutation.mutate(pendingDelete.id);
                  } else {
                    deleteMutation.mutate(pendingDelete.id);
                  }
                }}
              >
                {isDeletePending ? 'Deleting...' : 'Confirm Delete'}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default LibraryPage;
