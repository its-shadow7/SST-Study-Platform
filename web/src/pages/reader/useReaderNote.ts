import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Note, NoteIndexItem } from '@/types/note';
import { fetchNoteById } from '@/services/notesService';
import { toast } from 'sonner';

export type LoadErrorKind = 'locked' | 'not_found' | 'auth' | 'transient' | null;

interface UseReaderNoteArgs {
  termId?: string;
  subjectCode?: string;
  noteId?: string;
  notesIndex: NoteIndexItem[];
  indexLoading?: boolean;
  currentTermFormatted: string;
  isTermLocked: boolean;
  onResetHtmlState: () => void;
}

export function useReaderNote({
  termId,
  subjectCode,
  noteId,
  notesIndex,
  indexLoading = false,
  currentTermFormatted,
  isTermLocked,
  onResetHtmlState,
}: UseReaderNoteArgs) {
  const navigate = useNavigate();
  const [currentNote, setCurrentNote] = useState<Note | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadErrorKind, setLoadErrorKind] = useState<LoadErrorKind>(null);
  const activeRequestIdRef = useRef<number>(0);
  const onResetHtmlStateRef = useRef(onResetHtmlState);
  onResetHtmlStateRef.current = onResetHtmlState;

  // Auto-resolve valid note if noteId is missing or literally 'index'
  useEffect(() => {
    if (isTermLocked) {
      activeRequestIdRef.current += 1;
      setCurrentNote(null);
      onResetHtmlStateRef.current();
      setLoadError(null);
      setLoadErrorKind(null);
      setLoading(false);
      return;
    }

    if (!noteId || noteId === 'index') {
      if (notesIndex.length === 0) {
        if (!indexLoading) {
          activeRequestIdRef.current += 1;
          setCurrentNote(null);
          onResetHtmlStateRef.current();
          setLoadError(null);
          setLoadErrorKind(null);
          setLoading(false);
        }
        return;
      }
      const slug = currentTermFormatted.toLowerCase().replace(/\s+/g, '-');
      const firstNoteInTerm = notesIndex.find(
        (n) => n.term.toLowerCase() === currentTermFormatted.toLowerCase()
      );

      if (firstNoteInTerm) {
        navigate(
          `/term/${slug}/${firstNoteInTerm.subject_code.toLowerCase()}/${firstNoteInTerm.note_id}`,
          { replace: true }
        );
      } else {
        activeRequestIdRef.current += 1;
        setCurrentNote(null);
        onResetHtmlStateRef.current();
        setLoadError(null);
        setLoadErrorKind(null);
        setLoading(false);
      }
    }
  }, [noteId, notesIndex, indexLoading, currentTermFormatted, navigate, isTermLocked]);

  const loadNote = useCallback((id: string) => {
    const requestId = ++activeRequestIdRef.current;
    setLoading(true);
    setLoadError(null);
    setLoadErrorKind(null);
    onResetHtmlStateRef.current();
    fetchNoteById(id)
      .then((data) => {
        if (activeRequestIdRef.current !== requestId) return;
        setCurrentNote(data);
        setLoadError(null);
        setLoadErrorKind(null);
        setLoading(false);
      })
      .catch((err) => {
        if (activeRequestIdRef.current !== requestId) return;
        const errCode = String(err?.message || '');
        setCurrentNote(null);
        setLoading(false);

        if (errCode === 'TERM_LOCKED') {
          setLoadErrorKind('locked');
          setLoadError(
            'This lecture is restricted for your academic term or is not yet published.'
          );
          return;
        }
        if (errCode === 'NOTE_NOT_FOUND') {
          setLoadErrorKind('not_found');
          setLoadError(null);
          return;
        }
        if (errCode === 'AUTH_REQUIRED') {
          setLoadErrorKind('auth');
          setLoadError('Your session has expired. Sign in again to access this lecture.');
          return;
        }

        console.error(`Failed to load note ${id}:`, err);
        setLoadErrorKind('transient');
        setLoadError('Failed to load lecture note. Please check your network connection.');
        toast.error(`Could not load note: ${id}`);
      });
  }, []);

  // Fetch the active note
  useEffect(() => {
    if (!noteId || noteId === 'index' || isTermLocked) {
      activeRequestIdRef.current += 1;
      return;
    }
    const normalizedId = noteId.replace(/-l(\d)$/i, '-l0$1');
    if (normalizedId !== noteId) {
      navigate(
        `/term/${termId}/${subjectCode}/${normalizedId}${window.location.search}${window.location.hash}`,
        { replace: true }
      );
      return;
    }
    loadNote(noteId);
    return () => {
      activeRequestIdRef.current += 1;
    };
  }, [noteId, isTermLocked, termId, subjectCode, navigate, loadNote]);

  return {
    currentNote,
    loading,
    loadError,
    loadErrorKind,
    loadNote,
  };
}
