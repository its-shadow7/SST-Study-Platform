import { useCallback, useEffect, useRef, useState } from 'react';
import { AnnotationAnchor, BridgeRect, HighlightColor, LectureOutlineItem } from '@sst/lecture-bridge';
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
  targetAnnotationId: string | null;
  isolatedFrameRef: React.RefObject<IsolatedLectureFrameHandle | null>;
}

export function useReaderAnnotations({
  userId,
  currentNote,
  htmlOutline,
  targetAnnotationId,
  isolatedFrameRef,
}: UseReaderAnnotationsArgs) {
  const [annotations, setAnnotations] = useState<AnnotationItem[]>([]);
  const annotationsRef = useRef<AnnotationItem[]>(annotations);
  annotationsRef.current = annotations;
  const [collections, setCollections] = useState<AnnotationCollection[]>([]);
  const [detachedAnnotationIds, setDetachedAnnotationIds] = useState<Set<string>>(() => new Set());
  const [pendingSelection, setPendingSelection] = useState<AnnotationAnchor | null>(null);
  const [editingAnnotation, setEditingAnnotation] = useState<AnnotationItem | null>(null);
  const [toolbarRect, setToolbarRect] = useState<BridgeRect | null>(null);
  const hoverCloseTimerRef = useRef<number | null>(null);
  const isToolbarLockedRef = useRef<boolean>(false);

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
    if (!userId || !currentNote?.note_id || currentNote.content_format !== 'html_package') {
      setAnnotations([]);
      setCollections([]);
      setDetachedAnnotationIds(new Set());
      setPendingSelection(null);
      setEditingAnnotation(null);
      setToolbarRect(null);
      isToolbarLockedRef.current = false;
      return;
    }

    let active = true;
    setDetachedAnnotationIds(new Set());
    fetchAllLectureAnnotations(currentNote.note_id)
      .then((items) => {
        if (!active) return;
        setAnnotations(items);
      })
      .catch(() => {
        if (active) setAnnotations([]);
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
  }, [userId, currentNote?.note_id, currentNote?.content_format]);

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

    if (targetAnnotationId) {
      isolatedFrameRef.current?.jumpToAnnotation(targetAnnotationId);
    }
  }, [annotations, htmlOutline, currentNote?.content_format, targetAnnotationId, isolatedFrameRef]);

  const handleCreateAnnotation = async (
    color: HighlightColor,
    noteText: string,
    extra?: { tags?: string[]; collection_id?: string | null }
  ) => {
    if (!currentNote || !pendingSelection) return;
    try {
      const created = await createAnnotation({
        lecture_id: currentNote.note_id,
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
    }
  };

  const handleUpdateAnnotation = async (
    annotationId: string,
    updates: { color: HighlightColor; note: string; tags: string[]; collection_id?: string | null }
  ) => {
    try {
      const updated = await updateAnnotation(annotationId, updates);
      annotationsRef.current = annotationsRef.current.map((a) => (a.id === annotationId ? updated : a));
      setAnnotations((prev) => prev.map((a) => (a.id === annotationId ? updated : a)));
      setEditingAnnotation(null);
      setToolbarRect(null);
      isToolbarLockedRef.current = false;
      toast.success('Annotation updated');
    } catch {
      toast.error('Could not update annotation.');
    }
  };

  const handleDeleteAnnotation = async (annotationId: string) => {
    try {
      await deleteAnnotation(annotationId);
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
