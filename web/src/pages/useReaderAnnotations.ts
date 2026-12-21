import { useCallback, useEffect, useRef, useState } from 'react';
import { AnnotationAnchor, BridgeRect, HighlightColor, LectureOutlineItem } from '@sst/lecture-bridge';
import { appQueryClient } from '@/app/providers/QueryProvider';
import {
  AnnotationCollection,
  AnnotationItem,
  createAnnotation,
  deleteAnnotation,
  fetchAllLectureAnnotations,
  fetchAnnotationCollections,
  updateAnnotation,
} from '@/features/annotations/annotationsService';
import { IsolatedLectureFrameHandle } from '@/features/lecture-bridge/IsolatedLectureFrame';
import { Note } from '@/types/note';
import { toast } from 'sonner';

interface UseReaderAnnotationsArgs {
  userId?: string;
  currentNote: Note | null;
  htmlOutline: LectureOutlineItem[];
  frameReadyEpoch?: number;
  targetAnnotationId: string | null;
  isolatedFrameRef: React.RefObject<IsolatedLectureFrameHandle | null>;
}

export function useReaderAnnotations({
  userId,
  currentNote,
  htmlOutline,
  frameReadyEpoch = 0,
  targetAnnotationId,
  isolatedFrameRef,
}: UseReaderAnnotationsArgs) {
  const [annotations, setAnnotations] = useState<AnnotationItem[]>([]);
  const annotationsRef = useRef<AnnotationItem[]>(annotations);
  annotationsRef.current = annotations;
  const [collections, setCollections] = useState<AnnotationCollection[]>([]);
  const [annotationsError, setAnnotationsError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState<number>(0);
  const [detachedAnnotationIds, setDetachedAnnotationIds] = useState<Set<string>>(() => new Set());
  const [pendingSelection, setPendingSelection] = useState<AnnotationAnchor | null>(null);
  const [editingAnnotation, setEditingAnnotation] = useState<AnnotationItem | null>(null);
  const [toolbarRect, setToolbarRect] = useState<BridgeRect | null>(null);
  const hoverCloseTimerRef = useRef<number | null>(null);
  const isToolbarLockedRef = useRef<boolean>(false);
  const inFlightMutationRef = useRef<boolean>(false);
  const lastJumpedTargetRef = useRef<string | null>(null);
  const activeNoteIdRef = useRef<string | undefined>(currentNote?.note_id);
  activeNoteIdRef.current = currentNote?.note_id;

  const invalidateAnnotationQueries = useCallback(() => {
    if (!userId) return;
    void appQueryClient.invalidateQueries({ queryKey: [userId, 'annotations'] });
    void appQueryClient.invalidateQueries({ queryKey: [userId, 'recent-highlights'] });
  }, [userId]);

  const cancelHoverClose = useCallback(() => {
    if (hoverCloseTimerRef.current !== null) {
      window.clearTimeout(hoverCloseTimerRef.current);
      hoverCloseTimerRef.current = null;
    }
  }, []);

  const scheduleHoverClose = useCallback(() => {
    if (isToolbarLockedRef.current) return;
    cancelHoverClose();
    hoverCloseTimerRef.current = window.setTimeout(() => {
      if (!isToolbarLockedRef.current) {
        setEditingAnnotation(null);
        setToolbarRect(null);
      }
      hoverCloseTimerRef.current = null;
    }, 380);
  }, [cancelHoverClose]);

  useEffect(() => () => cancelHoverClose(), [cancelHoverClose]);

  useEffect(() => {
    lastJumpedTargetRef.current = null;
    if (!userId || !currentNote?.note_id || currentNote.content_format !== 'html_package') {
      setAnnotations([]);
      setCollections([]);
      setAnnotationsError(null);
      setDetachedAnnotationIds(new Set());
      setPendingSelection(null);
      setEditingAnnotation(null);
      setToolbarRect(null);
      isToolbarLockedRef.current = false;
      return;
    }

    let active = true;
    setDetachedAnnotationIds(new Set());
    setAnnotationsError(null);
    fetchAllLectureAnnotations(currentNote.note_id)
      .then((items) => {
        if (!active) return;
        setAnnotations(items);
        setAnnotationsError(null);
      })
      .catch(() => {
        if (!active) return;
        setAnnotations([]);
        setAnnotationsError('Could not load saved highlights.');
      });
    fetchAnnotationCollections()
      .then((res) => {
        if (!active) return;
        setCollections(res.collections || []);
      })
      .catch(() => {
        if (active) setCollections([]);
      });
    return () => {
      active = false;
    };
  }, [userId, currentNote?.note_id, currentNote?.content_format, reloadNonce]);

  const retryLoadAnnotations = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    if (currentNote?.content_format !== 'html_package') return;
    const payload = annotations.map((a) => ({
      annotationId: a.id,
      sectionId: a.section_id,
      blockId: a.block_id,
      selectedText: a.selected_text,
      prefix: a.prefix,
      suffix: a.suffix,
      startOffset: a.start_offset,
      endOffset: a.end_offset,
      color: a.color,
      hasNote: Boolean(a.note?.trim()),
    }));
    isolatedFrameRef.current?.restoreHighlights(payload);

    if (targetAnnotationId && currentNote.note_id) {
      const jumpKey = `${currentNote.note_id}:${targetAnnotationId}`;
      if (lastJumpedTargetRef.current !== jumpKey) {
        lastJumpedTargetRef.current = jumpKey;
        isolatedFrameRef.current?.jumpToAnnotation(targetAnnotationId);
      }
    }
  }, [annotations, htmlOutline, frameReadyEpoch, currentNote?.content_format, currentNote?.note_id, targetAnnotationId, isolatedFrameRef]);

  const handleCreateAnnotation = async (
    color: HighlightColor,
    noteText: string,
    extra?: { tags?: string[]; collection_id?: string | null }
  ) => {
    if (!currentNote || !pendingSelection || inFlightMutationRef.current) return;
    const targetNoteId = currentNote.note_id;
    inFlightMutationRef.current = true;
    try {
      const created = await createAnnotation({
        lecture_id: targetNoteId,
        source_type: 'html_package',
        section_id: pendingSelection.sectionId,
        block_id: pendingSelection.blockId,
        selected_text: pendingSelection.selectedText,
        prefix: pendingSelection.prefix,
        suffix: pendingSelection.suffix,
        start_offset: pendingSelection.startOffset,
        end_offset: pendingSelection.endOffset,
        content_version: currentNote.html_package?.current_version || 1,
        color,
        note: noteText,
        tags: extra?.tags || [],
        collection_id: extra?.collection_id ?? null,
      });
      invalidateAnnotationQueries();
      if (activeNoteIdRef.current !== targetNoteId) return;
      annotationsRef.current = [...annotationsRef.current, created];
      setAnnotations((prev) => [...prev, created]);
      cancelHoverClose();
      setEditingAnnotation(null);
      setPendingSelection(null);
      setToolbarRect(null);
      isToolbarLockedRef.current = false;
      toast.success('Highlight saved');
    } catch {
      toast.error('Could not save highlight.');
    } finally {
      inFlightMutationRef.current = false;
    }
  };

  const handleUpdateAnnotation = async (
    annotationId: string,
    updates: { color: HighlightColor; note: string; tags: string[]; collection_id?: string | null }
  ) => {
    if (inFlightMutationRef.current) return;
    const targetNoteId = currentNote?.note_id;
    inFlightMutationRef.current = true;
    try {
      const updated = await updateAnnotation(annotationId, updates);
      invalidateAnnotationQueries();
      if (activeNoteIdRef.current !== targetNoteId) return;
      annotationsRef.current = annotationsRef.current.map((a) => (a.id === annotationId ? updated : a));
      setAnnotations((prev) => prev.map((a) => (a.id === annotationId ? updated : a)));
      setEditingAnnotation(null);
      setToolbarRect(null);
      isToolbarLockedRef.current = false;
      toast.success('Annotation updated');
    } catch {
      toast.error('Could not update annotation.');
    } finally {
      inFlightMutationRef.current = false;
    }
  };

  const handleDeleteAnnotation = async (annotationId: string) => {
    if (inFlightMutationRef.current) return;
    const targetNoteId = currentNote?.note_id;
    inFlightMutationRef.current = true;
    try {
      await deleteAnnotation(annotationId);
      invalidateAnnotationQueries();
      if (activeNoteIdRef.current !== targetNoteId) return;
      annotationsRef.current = annotationsRef.current.filter((a) => a.id !== annotationId);
      setAnnotations((prev) => prev.filter((a) => a.id !== annotationId));
      setDetachedAnnotationIds((prev) => {
        if (!prev.has(annotationId)) return prev;
        const next = new Set(prev);
        next.delete(annotationId);
        return next;
      });
      if (editingAnnotation?.id === annotationId) {
        cancelHoverClose();
        isToolbarLockedRef.current = false;
        setEditingAnnotation(null);
        setToolbarRect(null);
      }
      toast.success('Annotation deleted');
    } catch {
      toast.error('Could not delete annotation.');
    } finally {
      inFlightMutationRef.current = false;
    }
  };

  const handleSelection = (anchor: AnnotationAnchor, rect: BridgeRect) => {
    cancelHoverClose();
    isToolbarLockedRef.current = true;
    setEditingAnnotation(null);
    setPendingSelection(anchor);
    setToolbarRect(rect);
  };

  const handleHighlightClick = (annId: string, rect: BridgeRect) => {
    const found = annotationsRef.current.find((a) => a.id === annId) || null;
    if (found) {
      cancelHoverClose();
      isToolbarLockedRef.current = true;
      setPendingSelection(null);
      setEditingAnnotation(found);
      setToolbarRect(rect);
    }
  };

  const handleHighlightHover = (annId: string, rect: BridgeRect) => {
    cancelHoverClose();
    if (pendingSelection || (isToolbarLockedRef.current && editingAnnotation)) return;
    const found = annotationsRef.current.find((a) => a.id === annId) || null;
    if (found) {
      isToolbarLockedRef.current = false;
      setEditingAnnotation(found);
      setToolbarRect(rect);
    }
  };

  const openAnnotationEditor = (ann: AnnotationItem) => {
    cancelHoverClose();
    isToolbarLockedRef.current = true;
    setPendingSelection(null);
    setEditingAnnotation(ann);
    setToolbarRect(null);
  };

  const lockToolbar = () => {
    cancelHoverClose();
    isToolbarLockedRef.current = true;
  };

  const closeToolbar = () => {
    cancelHoverClose();
    isToolbarLockedRef.current = false;
    setPendingSelection(null);
    setEditingAnnotation(null);
    setToolbarRect(null);
  };

  return {
    annotations,
    annotationsError,
    retryLoadAnnotations,
    collections,
    detachedAnnotationIds,
    setDetachedAnnotationIds,
    pendingSelection,
    editingAnnotation,
    toolbarRect,
    cancelHoverClose,
    scheduleHoverClose,
    handleCreateAnnotation,
    handleUpdateAnnotation,
    handleDeleteAnnotation,
    handleSelection,
    handleHighlightClick,
    handleHighlightHover,
    openAnnotationEditor,
    lockToolbar,
    closeToolbar,
  };
}
