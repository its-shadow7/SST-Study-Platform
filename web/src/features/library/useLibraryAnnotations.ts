import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  HighlightColor,
  createAnnotationCollection,
  deleteAnnotation,
  deleteAnnotationCollection,
  fetchAnnotationCollections,
  fetchAnnotations,
  updateAnnotation,
} from '@/features/annotations/annotationsService';

export type LibraryTab = 'highlights' | 'notes' | 'bookmarks' | 'collections';
export const LIBRARY_PAGE_LIMIT = 20;

export function useLibraryAnnotations(userId?: string) {
  const queryClient = useQueryClient();
  const scopeKey = userId || 'anon';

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
  const [editingId, setEditingId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'annotation' | 'collection';
    id: string;
    label: string;
  } | null>(null);

  const currentCursor = cursorStack[cursorStack.length - 1] || undefined;
  const pageIndex = cursorStack.length - 1;
  const offset = currentCursor ? pageIndex * LIBRARY_PAGE_LIMIT : fallbackOffset;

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
      limit: LIBRARY_PAGE_LIMIT,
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
    enabled: Boolean(userId) && (activeTab === 'highlights' || activeTab === 'notes'),
  });

  const collectionsQuery = useQuery({
    queryKey: [scopeKey, 'annotation-collections'],
    queryFn: fetchAnnotationCollections,
    enabled: Boolean(userId),
  });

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

  const invalidateAnnotationViews = () => {
    void queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotations'] });
    void queryClient.invalidateQueries({ queryKey: [scopeKey, 'recent-highlights'] });
  };

  const updateMutation = useMutation({
    mutationFn: ({
      id,
      updates,
    }: {
      id: string;
      updates: Parameters<typeof updateAnnotation>[1];
    }) => updateAnnotation(id, updates),
    onSuccess: () => {
      invalidateAnnotationViews();
      setEditingId(null);
      toast.success('Annotation updated');
    },
    onError: () => toast.error('Could not update annotation'),
  });

  const deleteMutation = useMutation({
    mutationFn: deleteAnnotation,
    onSuccess: () => {
      invalidateAnnotationViews();
      setPendingDelete(null);
      toast.success('Annotation deleted');
    },
    onError: () => toast.error('Could not delete annotation'),
  });

  const createCollectionMutation = useMutation({
    mutationFn: ({ name, description }: { name: string; description: string }) =>
      createAnnotationCollection(name, description),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotation-collections'] });
      toast.success('Collection created');
    },
    onError: (err: any) => toast.error(err?.message || 'Could not create collection'),
  });

  const deleteCollectionMutation = useMutation({
    mutationFn: deleteAnnotationCollection,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [scopeKey, 'annotation-collections'] });
      invalidateAnnotationViews();
      setPendingDelete(null);
      toast.success('Collection deleted');
    },
    onError: () => toast.error('Could not delete collection'),
  });

  const collections = collectionsQuery.data?.collections || [];
  const collectionMap = useMemo(() => {
    const map = new Map<string, string>();
    collections.forEach((c) => map.set(c.id, c.name));
    return map;
  }, [collections]);

  const goPrevPage = () => {
    if (cursorStack.length > 1) {
      setCursorStack((prev) => prev.slice(0, -1));
    } else {
      setFallbackOffset((prev) => Math.max(0, prev - LIBRARY_PAGE_LIMIT));
    }
  };

  const goNextPage = () => {
    const next = annotationsQuery.data?.next_cursor;
    if (next) {
      setCursorStack((prev) => [...prev, next]);
    } else {
      setFallbackOffset((prev) => prev + LIBRARY_PAGE_LIMIT);
    }
  };

  return {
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
  };
}
