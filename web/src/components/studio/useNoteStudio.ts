import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { fetchNoteById, saveNote, deleteNote } from '@/services/notesService';
import { Note } from '@/types/note';
import {
  createBlankQuestion,
  createBlankSection,
  DEFAULT_NOTE_STATE,
  normalizeLoadedNote,
} from './studioDefaults';

export type StudioTab = 'editor' | 'preview' | 'json';

export function useNoteStudio(noteId?: string) {
  const navigate = useNavigate();
  const isEditing = Boolean(noteId);

  const [note, setNote] = useState<Note>(DEFAULT_NOTE_STATE);
  const [loading, setLoading] = useState<boolean>(isEditing);
  const [saving, setSaving] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<StudioTab>('editor');
  const [activeSectionIdx, setActiveSectionIdx] = useState<number>(0);
  const [activeQuestionIdx, setActiveQuestionIdx] = useState<number>(0);
  const [rawJsonText, setRawJsonText] = useState<string>('');
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState<boolean>(false);

  useEffect(() => {
    if (!isEditing || !noteId) return;

    let mounted = true;
    setLoading(true);

    fetchNoteById(noteId)
      .then((data) => {
        if (!mounted) return;
        const normalized = normalizeLoadedNote(data);
        setNote(normalized);
        setRawJsonText(JSON.stringify(normalized, null, 2));
      })
      .catch((err) => {
        toast.error(`Could not load lecture: ${err.message}`);
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });

    return () => {
      mounted = false;
    };
  }, [noteId, isEditing]);

  useEffect(() => {
    if (activeTab === 'json') {
      setRawJsonText(JSON.stringify(note, null, 2));
    }
  }, [activeTab, note]);

  const handleSave = async (status: 'draft' | 'approved' = note.approval_status as any) => {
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
      const saved = await saveNote(payload);
      setNote(saved);
      toast.success(
        status === 'approved'
          ? 'Lecture note published to catalogue.'
          : 'Lecture draft saved successfully.'
      );
      if (!isEditing) {
        navigate(`/studio/${saved.note_id}`, { replace: true });
      }
    } catch (err: any) {
      toast.error(`Save failed: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!note.note_id) return;
    setSaving(true);
    try {
      await deleteNote(note.note_id);
      toast.success(`Note '${note.note_id}' permanently deleted.`);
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
      setNote(parsed);
      setActiveTab('editor');
      toast.success('Imported note JSON into Studio.');
    } catch (err: any) {
      toast.error(`Invalid JSON: ${err.message}`);
    }
  };

  const copyJsonToClipboard = () => {
    navigator.clipboard.writeText(rawJsonText);
    setCopiedJson(true);
    toast.success('Note JSON copied to clipboard.');
    setTimeout(() => setCopiedJson(false), 2000);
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
