import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { NoteIndexItem } from '@/types/note';
import { useAuth } from '@/context/AuthContext';
import { useBookmarks } from '@/context/BookmarkContext';
import { useDialogFocusTrap } from '@/shared/hooks/useDialogFocusTrap';
import {
  AnnotationItem,
  HighlightColor,
  createAnnotationCollection,
  deleteAnnotation,
  deleteAnnotationCollection,
  fetchAnnotationCollections,
  fetchAnnotations,
  updateAnnotation,
} from '@/features/annotations/annotationsService';
import { Badge, Button, Card, EmptyState, Skeleton } from '@/shared/ui';
import {
  AlertTriangle,
  ArrowRight,
  Bookmark,
  Edit2,
  FolderOpen,
  Highlighter,
  Plus,
  RotateCcw,
  Search,
  StickyNote,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';

interface LibraryPageProps {
  notes: NoteIndexItem[];
}

type LibraryTab = 'highlights' | 'notes' | 'bookmarks' | 'collections';

const PAGE_LIMIT = 20;

const COLOR_STRIPE: Record<HighlightColor, string> = {
  yellow: 'border-l-amber-400',
  blue: 'border-l-blue-500',
  green: 'border-l-emerald-500',
  pink: 'border-l-pink-500',
};

function buildJumpUrl(ann: AnnotationItem, note?: NoteIndexItem): string {
  if (note) {
    const termSlug = note.term.toLowerCase().replace(/\s+/g, '-');
    const subjectSlug = (note.subject_code || 'general').toLowerCase();
    return `/term/${termSlug}/${subjectSlug}/${note.note_id}?annotationId=${encodeURIComponent(ann.id)}`;
  }
  return `/read/${encodeURIComponent(ann.lecture_id)}?annotationId=${encodeURIComponent(ann.id)}`;
}

export const LibraryPage: React.FC<LibraryPageProps> = ({ notes }) => {
  const { user } = useAuth();
  const { bookmarks, toggleBookmark } = useBookmarks();
  const queryClient = useQueryClient();
  const scopeKey = user?.user_id || 'anon';

  const [activeTab, setActiveTab] = useState<LibraryTab>('highlights');
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearchQuery, setDebouncedSearchQuery] = useState('');
  const [lectureFilter, setLectureFilter] = useState('');
  const [colorFilter, setColorFilter] = useState<'' | HighlightColor>('');
  const [tagFilter, setTagFilter] = useState('');
  const [debouncedTagFilter, setDebouncedTagFilter] = useState('');
  const [collectionFilter, setCollectionFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<'' | 'anchored' | 'detached'>('');
  const [sortOrder, setSortOrder] = useState<'newest' | 'oldest'>('newest');
  const [cursorStack, setCursorStack] = useState<Array<string | null>>([null]);
  const [fallbackOffset, setFallbackOffset] = useState(0);
  const [knownTotal, setKnownTotal] = useState<number | null>(null);
  const currentCursor = cursorStack[cursorStack.length - 1] || undefined;
  const pageIndex = cursorStack.length - 1;
  const offset = currentCursor ? pageIndex * PAGE_LIMIT : fallbackOffset;
  const setOffset = (updater: number | ((prev: number) => number)) => {
    const nextOffset = typeof updater === 'function' ? updater(offset) : updater;
    if (nextOffset === 0) {
      setCursorStack([null]);
      setFallbackOffset(0);
    } else {
      setFallbackOffset(nextOffset);
    }
  };

  useEffect(() => {
    if (searchQuery === debouncedSearchQuery) return;
    const timer = window.setTimeout(() => {
      setDebouncedSearchQuery(searchQuery);
      setCursorStack([null]);
      setFallbackOffset(0);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchQuery, debouncedSearchQuery]);

  useEffect(() => {
    if (tagFilter === debouncedTagFilter) return;
    const timer = window.setTimeout(() => {
      setDebouncedTagFilter(tagFilter);
      setCursorStack([null]);
      setFallbackOffset(0);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [tagFilter, debouncedTagFilter]);

  // Inline annotation edit state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editColor, setEditColor] = useState<HighlightColor>('yellow');
  const [editNote, setEditNote] = useState('');
  const [editTags, setEditTags] = useState('');

  // Permanent deletion confirmation state
  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'annotation' | 'collection';
    id: string;
    label: string;
  } | null>(null);
  const confirmDialogRef = useRef<HTMLDivElement | null>(null);

  // New collection form state
  const [newColName, setNewColName] = useState('');
  const [newColDesc, setNewColDesc] = useState('');

  const noteById = useMemo(() => {
    const map = new Map<string, NoteIndexItem>();
    notes.forEach((n) => map.set(n.note_id, n));
    return map;
  }, [notes]);

  const queryFilters = useMemo(
    () => ({
      q: debouncedSearchQuery.trim() || undefined,
      lecture_id: lectureFilter || undefined,
      color: colorFilter || undefined,
      tag: debouncedTagFilter.trim() || undefined,
      collection_id: collectionFilter || undefined,
      status: statusFilter || undefined,
      has_note: activeTab === 'notes' ? true : undefined,
      sort: sortOrder,
      limit: PAGE_LIMIT,
      ...(currentCursor ? { cursor: currentCursor } : { offset: fallbackOffset }),
    }),
    [
      activeTab,
      collectionFilter,
      colorFilter,
      currentCursor,
      debouncedSearchQuery,
      debouncedTagFilter,
      fallbackOffset,
      lectureFilter,
      sortOrder,
      statusFilter,
    ]
  );

  const annotationsQuery = useQuery({
    queryKey: [scopeKey, 'annotations', queryFilters],
    queryFn: () => fetchAnnotations(queryFilters),
    enabled: Boolean(user?.user_id) && (activeTab === 'highlights' || activeTab === 'notes'),
  });

  const collectionsQuery = useQuery({
    queryKey: [scopeKey, 'annotation-collections'],
    queryFn: fetchAnnotationCollections,
    enabled: Boolean(user?.user_id),
  });

  const collections = collectionsQuery.data?.collections || [];
  const collectionMap = useMemo(() => {
    const map = new Map<string, string>();
    collections.forEach((c) => map.set(c.id, c.name));
    return map;
  }, [collections]);

  const updateMutation = useMutation({
    mutationFn: ({
      id,
      updates,
    }: {
      id: string;
      updates: Parameters<typeof updateAnnotation>[1];
    }) => updateAnnotation(id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotations'] });
      setEditingId(null);
      toast.success('Annotation updated');
    },
    onError: () => toast.error('Could not update annotation'),
  });

  const deleteMutation = useMutation({
    mutationFn: deleteAnnotation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotations'] });
      setPendingDelete(null);
      toast.success('Annotation deleted');
    },
    onError: () => toast.error('Could not delete annotation'),
  });

  const createCollectionMutation = useMutation({
    mutationFn: () => createAnnotationCollection(newColName, newColDesc),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotation-collections'] });
      setNewColName('');
      setNewColDesc('');
      toast.success('Collection created');
    },
    onError: (err: any) => toast.error(err?.message || 'Could not create collection'),
  });

  const deleteCollectionMutation = useMutation({
    mutationFn: deleteAnnotationCollection,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotation-collections'] });
      queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotations'] });
      setPendingDelete(null);
      toast.success('Collection deleted');
    },
    onError: () => toast.error('Could not delete collection'),
  });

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

  const startEdit = (ann: AnnotationItem) => {
    setEditingId(ann.id);
    setEditColor(ann.color);
    setEditNote(ann.note);
    setEditTags(ann.tags.join(', '));
  };

  const tabs: { id: LibraryTab; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
    { id: 'highlights', label: 'Highlights', icon: Highlighter },
    { id: 'notes', label: 'Notes', icon: StickyNote },
    { id: 'bookmarks', label: `Bookmarks (${bookmarks.length})`, icon: Bookmark },
    { id: 'collections', label: `Collections (${collections.length})`, icon: FolderOpen },
  ];

  const items = annotationsQuery.data?.items || [];
  const rawTotal = annotationsQuery.data?.total;
  useEffect(() => {
    if (typeof rawTotal === 'number') {
      setKnownTotal(rawTotal);
    }
  }, [rawTotal]);
  useEffect(() => {
    setKnownTotal(null);
  }, [
    activeTab,
    collectionFilter,
    colorFilter,
    debouncedSearchQuery,
    debouncedTagFilter,
    lectureFilter,
    sortOrder,
    statusFilter,
  ]);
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
            onChange={(e) => {
              setSearchQuery(e.target.value);
            }}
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
            onChange={(e) => {
              setTagFilter(e.target.value);
            }}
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
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void annotationsQuery.refetch()}
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Retry</span>
              </Button>
            </Card>
          ) : items.length === 0 ? (
            <EmptyState
              icon={activeTab === 'notes' ? <StickyNote className="w-5 h-5" /> : <Highlighter className="w-5 h-5" />}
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
              {items.map((ann) => {
                const noteMeta = noteById.get(ann.lecture_id);
                const isEditing = editingId === ann.id;
                const jumpUrl = buildJumpUrl(ann, noteMeta);

                return (
                  <Card
                    key={ann.id}
                    className={`border-l-4 ${COLOR_STRIPE[ann.color]} space-y-2.5`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone="accent">{noteMeta?.subject_code || 'Lecture'}</Badge>
                        <span className="text-xs font-medium text-[var(--text-primary)]">
                          {noteMeta?.topic_title || ann.lecture_id}
                        </span>
                        {ann.status === 'detached' && <Badge tone="warning">Detached</Badge>}
                        {ann.collection_id && collectionMap.get(ann.collection_id) && (
                          <Badge>{collectionMap.get(ann.collection_id)}</Badge>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5">
                        <select
                          aria-label={`Assign collection for ${ann.id}`}
                          value={ann.collection_id || ''}
                          onChange={(e) =>
                            updateMutation.mutate({
                              id: ann.id,
                              updates: { collection_id: e.target.value || null },
                            })
                          }
                          className="h-7 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[11px] text-[var(--text-secondary)]"
                        >
                          <option value="">No Collection</option>
                          {collections.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name}
                            </option>
                          ))}
                        </select>

                        <button
                          type="button"
                          aria-label={`Edit ${ann.id}`}
                          onClick={() => startEdit(ann)}
                          className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
                        >
                          <Edit2 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${ann.id}`}
                          onClick={() =>
                            setPendingDelete({
                              kind: 'annotation',
                              id: ann.id,
                              label: ann.selected_text.slice(0, 80),
                            })
                          }
                          className="p-1.5 rounded text-[var(--text-muted)] hover:text-rose-500 hover:bg-rose-500/10"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>

                    <blockquote className="text-xs text-[var(--text-primary)] bg-[var(--bg-subtle)]/50 px-3 py-2 rounded border border-[var(--border-subtle)]">
                      &ldquo;{ann.selected_text}&rdquo;
                    </blockquote>

                    {isEditing ? (
                      <div className="space-y-2 pt-1">
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-[var(--text-muted)]">Color:</span>
                          {(['yellow', 'blue', 'green', 'pink'] as HighlightColor[]).map((c) => (
                            <button
                              key={c}
                              type="button"
                              onClick={() => setEditColor(c)}
                              className={`px-2 py-0.5 rounded text-[11px] border ${
                                editColor === c
                                  ? 'border-[var(--accent-primary)] font-semibold'
                                  : 'border-[var(--border-subtle)]'
                              }`}
                            >
                              {c}
                            </button>
                          ))}
                        </div>
                        <label htmlFor={`library-edit-note-${ann.id}`} className="sr-only">
                          Personal note
                        </label>
                        <textarea
                          id={`library-edit-note-${ann.id}`}
                          value={editNote}
                          onChange={(e) => setEditNote(e.target.value)}
                          rows={2}
                          placeholder="Personal note..."
                          className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                        />
                        <label htmlFor={`library-edit-tags-${ann.id}`} className="sr-only">
                          Tags (comma-separated)
                        </label>
                        <input
                          id={`library-edit-tags-${ann.id}`}
                          type="text"
                          value={editTags}
                          onChange={(e) => setEditTags(e.target.value)}
                          placeholder="Tags (comma-separated)"
                          className="w-full h-8 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 text-xs text-[var(--text-primary)]"
                        />
                        <div className="flex justify-end gap-2">
                          <Button size="sm" variant="ghost" onClick={() => setEditingId(null)}>
                            Cancel
                          </Button>
                          <Button
                            size="sm"
                            variant="primary"
                            onClick={() =>
                              updateMutation.mutate({
                                id: ann.id,
                                updates: {
                                  color: editColor,
                                  note: editNote,
                                  tags: editTags
                                    .split(',')
                                    .map((t) => t.trim().toLowerCase())
                                    .filter(Boolean),
                                },
                              })
                            }
                          >
                            Save
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <>
                        {ann.note && (
                          <p className="text-xs text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed">
                            {ann.note}
                          </p>
                        )}
                        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                          <div className="flex flex-wrap items-center gap-1">
                            {ann.tags.map((t) => (
                              <Badge key={t}>#{t}</Badge>
                            ))}
                          </div>
                          <Link
                            to={jumpUrl}
                            className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-primary)] hover:underline"
                          >
                            <span>Jump to passage</span>
                            <ArrowRight className="w-3 h-3" />
                          </Link>
                        </div>
                      </>
                    )}
                  </Card>
                );
              })}

              {/* Pagination */}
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
                    onClick={() => {
                      if (cursorStack.length > 1) {
                        setCursorStack((prev) => prev.slice(0, -1));
                      } else {
                        setFallbackOffset((prev) => Math.max(0, prev - PAGE_LIMIT));
                      }
                    }}
                  >
                    Previous
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={!hasMore}
                    onClick={() => {
                      const next = annotationsQuery.data?.next_cursor;
                      if (next) {
                        setCursorStack((prev) => [...prev, next]);
                      } else {
                        setFallbackOffset((prev) => prev + PAGE_LIMIT);
                      }
                    }}
                  >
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
        bookmarkedNotes.length === 0 ? (
          <EmptyState
            icon={<Bookmark className="w-5 h-5" />}
            title={bookmarks.length === 0 ? 'No bookmarks yet' : 'No matching bookmarks'}
            description={
              bookmarks.length === 0
                ? 'Bookmark lectures inside the Reader to organize quick study references here.'
                : 'Try adjusting your search query.'
            }
          />
        ) : (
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
                    onClick={() => toggleBookmark(note.note_id)}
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
        )
      )}

      {/* Collections Tab */}
      {activeTab === 'collections' && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Create Collection
            </h2>
            <div className="flex flex-col sm:flex-row gap-2">
              <div className="flex-1">
                <label htmlFor="library-new-collection-name" className="sr-only">
                  Collection name
                </label>
                <input
                  id="library-new-collection-name"
                  type="text"
                  value={newColName}
                  onChange={(e) => setNewColName(e.target.value)}
                  placeholder="Collection name (e.g. Midterm Prep)"
                  className="w-full h-9 px-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-xs text-[var(--text-primary)]"
                />
              </div>
              <div className="flex-1">
                <label htmlFor="library-new-collection-desc" className="sr-only">
                  Collection description
                </label>
                <input
                  id="library-new-collection-desc"
                  type="text"
                  value={newColDesc}
                  onChange={(e) => setNewColDesc(e.target.value)}
                  placeholder="Optional description..."
                  className="w-full h-9 px-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-xs text-[var(--text-primary)]"
                />
              </div>
              <Button
                variant="primary"
                disabled={!newColName.trim() || createCollectionMutation.isPending}
                onClick={() => createCollectionMutation.mutate()}
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Create</span>
              </Button>
            </div>
          </Card>

          {collections.length === 0 ? (
            <EmptyState
              icon={<FolderOpen className="w-5 h-5" />}
              title="No collections yet"
              description="Group related highlights across courses into flat collections like Midterm Prep or Computer Networks."
            />
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {collections.map((col) => (
                <Card key={col.id} className="flex items-start justify-between gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      setCollectionFilter(col.id);
                      setActiveTab('highlights');
                      setOffset(0);
                    }}
                    className="text-left min-w-0 flex-1 space-y-1 group"
                  >
                    <h3 className="text-sm font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-primary)] truncate">
                      {col.name}
                    </h3>
                    {col.description && (
                      <p className="text-xs text-[var(--text-secondary)] line-clamp-2">
                        {col.description}
                      </p>
                    )}
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete collection ${col.name}`}
                    onClick={() =>
                      setPendingDelete({
                        kind: 'collection',
                        id: col.id,
                        label: col.name,
                      })
                    }
                    className="p-1.5 rounded text-[var(--text-muted)] hover:text-rose-500 hover:bg-rose-500/10 shrink-0"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </Card>
              ))}
            </div>
          )}
        </div>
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
