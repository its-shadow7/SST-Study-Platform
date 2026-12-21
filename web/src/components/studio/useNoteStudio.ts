import { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { clearNotesCache, fetchNoteById, saveNote, deleteNote } from '@/services/notesService';
import { Note } from '@/types/note';
import {
  createBlankQuestion,
  createBlankSection,
  createDefaultNoteState,
  normalizeLoadedNote,
} from './studioDefaults';

export type StudioTab = 'editor' | 'preview' | 'json';

export function useNoteStudio(noteId?: string) {
  const navigate = useNavigate();
  const isEditing = Boolean(noteId);

  const [note, setNote] = useState<Note>(() => createDefaultNoteState());
  const [loading, setLoading] = useState<boolean>(isEditing);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState<number>(0);
  const [saving, setSaving] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<StudioTab>('editor');
  const [activeSectionIdx, setActiveSectionIdx] = useState<number>(0);
  const [activeQuestionIdx, setActiveQuestionIdx] = useState<number>(0);
  const [rawJsonText, setRawJsonText] = useState<string>('');
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState<boolean>(false);

  const skipNextFetchForIdRef = useRef<string | null>(null);
  const copiedTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copiedTimerRef.current !== null) {
        window.clearTimeout(copiedTimerRef.current);
      }
    };
  }, []);

  const reloadNote = useCallback(() => {
    clearNotesCache();
    setReloadNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    setActiveSectionIdx(0);
    setActiveQuestionIdx(0);
    setDeleteConfirmOpen(false);
    setLoadError(null);

    if (!isEditing || !noteId) {
      setNote(createDefaultNoteState());
      setRawJsonText('');
      setLoading(false);
      return;
    }

    if (skipNextFetchForIdRef.current === noteId) {
      skipNextFetchForIdRef.current = null;
      setLoading(false);
      return;
    }

    let mounted = true;
    setNote(createDefaultNoteState());
    setRawJsonText('');
    setLoading(true);

    fetchNoteById(noteId)
      .then((data) => {
        if (!mounted) return;
        const normalized = normalizeLoadedNote(data);
        setNote(normalized);
        setRawJsonText(JSON.stringify(normalized, null, 2));
      })
      .catch((err) => {
        if (!mounted) return;
        const message = err?.message || 'Failed to load lecture note.';
        setLoadError(message);
        toast.error(`Could not load lecture: ${message}`);
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });

    return () => {
      mounted = false;
    };
  }, [noteId, isEditing, reloadNonce]);

  useEffect(() => {
    if (activeTab === 'json') {
      setRawJsonText(JSON.stringify(note, null, 2));
    }
  }, [activeTab, note]);

  const handleSave = async (status: 'draft' | 'approved' = note.approval_status as any) => {
    if (loading || loadError) return;
    if (!note.note_id.trim()) {
      toast.error('Note ID is required (e.g. cml-t5-l02)');
      return;
    }
    if (!note.topic_title.trim()) {
      toast.error('Topic title is required');
      return;
    }

    setSaving(true);
    const payload: Note = {
      ...note,
      approval_status: status,
      last_updated: new Date().toISOString(),
    };

    try {
      const saved = normalizeLoadedNote(await saveNote(payload));
      setNote(saved);
      setRawJsonText(JSON.stringify(saved, null, 2));
      toast.success(
        status === 'approved'
          ? 'Lecture note published to catalogue.'
          : 'Lecture draft saved successfully.'
      );
      if (!isEditing) {
        skipNextFetchForIdRef.current = saved.note_id;
        navigate(`/studio/${saved.note_id}`, { replace: true });
      }
    } catch (err: any) {
      toast.error(`Save failed: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    const targetId = noteId || note.note_id;
    if (!targetId || loading || loadError) return;
    setSaving(true);
    try {
      await deleteNote(targetId);
      toast.success(`Note '${targetId}' permanently deleted.`);
      navigate('/terms');
    } catch (err: any) {
      toast.error(`Delete failed: ${err.message}`);
    } finally {
      setSaving(false);
      setDeleteConfirmOpen(false);
    }
  };

  const handleJsonImport = () => {
    try {
      const parsed = JSON.parse(rawJsonText);
      if (!parsed.note_id) {
        throw new Error("JSON must contain at least a 'note_id' string.");
      }
      const normalized = normalizeLoadedNote(parsed);
      if (note.content_format === 'html_package' && note.html_package && !normalized.html_package) {
        normalized.content_format = 'html_package';
        normalized.html_package = note.html_package;
        normalized.schema_version = Math.max(normalized.schema_version || 1, note.schema_version || 2);
      }
      setNote(normalized);
      setActiveTab('editor');
      toast.success('Imported note JSON into Studio.');
    } catch (err: any) {
      toast.error(`Invalid JSON: ${err.message}`);
    }
  };

  const copyJsonToClipboard = async () => {
    try {
      await navigator.clipboard.writeText(rawJsonText);
      setCopiedJson(true);
      toast.success('Note JSON copied to clipboard.');
      if (copiedTimerRef.current !== null) {
        window.clearTimeout(copiedTimerRef.current);
      }
      copiedTimerRef.current = window.setTimeout(() => {
        setCopiedJson(false);
        copiedTimerRef.current = null;
      }, 2000);
    } catch {
      toast.error('Unable to copy JSON to clipboard. Check browser permissions.');
    }
  };

  const addSection = () => {
    const newSec = createBlankSection(note.sections.length + 1);
    setNote((prev) => ({ ...prev, sections: [...prev.sections, newSec] }));
    setActiveSectionIdx(note.sections.length);
  };

  const removeSection = (idx: number) => {
    if (note.sections.length <= 1) {
      toast.error('A note must contain at least one section.');
      return;
    }
    setNote((prev) => ({
      ...prev,
      sections: prev.sections.filter((_, i) => i !== idx),
    }));
    setActiveSectionIdx(Math.max(0, idx - 1));
  };

  const moveSection = (idx: number, direction: 'up' | 'down') => {
    const targetIdx = direction === 'up' ? idx - 1 : idx + 1;
    if (targetIdx < 0 || targetIdx >= note.sections.length) return;
    const copy = [...note.sections];
    const temp = copy[idx];
    copy[idx] = copy[targetIdx];
    copy[targetIdx] = temp;
    setNote((prev) => ({ ...prev, sections: copy }));
    setActiveSectionIdx(targetIdx);
  };

  const questionsList = note.quiz?.questions || [];

  const addQuestion = () => {
    const newQ = createBlankQuestion(questionsList.length + 1);
    setNote((prev) => ({
      ...prev,
      quiz: {
        ...(prev.quiz || { title: 'Quiz', description: '', estimated_minutes: 15, questions: [] }),
        questions: [...(prev.quiz?.questions || []), newQ],
      },
    }));
    setActiveQuestionIdx(questionsList.length);
  };

  const removeQuestion = (idx: number) => {
    setNote((prev) => ({
      ...prev,
      quiz: {
        ...(prev.quiz || { title: 'Quiz', description: '', estimated_minutes: 15, questions: [] }),
        questions: (prev.quiz?.questions || []).filter((_, i) => i !== idx),
      },
    }));
    setActiveQuestionIdx(Math.max(0, idx - 1));
  };

  return {
    isEditing,
    note,
    setNote,
    loading,
    loadError,
    reloadNote,
    saving,
    activeTab,
    setActiveTab,
    activeSectionIdx,
    setActiveSectionIdx,
    activeQuestionIdx,
    setActiveQuestionIdx,
    rawJsonText,
    setRawJsonText,
    copiedJson,
    deleteConfirmOpen,
    setDeleteConfirmOpen,
    questionsList,
    handleSave,
    handleDelete,
    handleJsonImport,
    copyJsonToClipboard,
    addSection,
    removeSection,
    moveSection,
    addQuestion,
    removeQuestion,
  };
}
