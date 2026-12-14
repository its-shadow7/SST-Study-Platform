import React, { useState, useEffect, useRef, useMemo } from 'react';
import { useParams, useNavigate, useSearchParams, useLocation } from 'react-router-dom';
import { Note, NoteIndexItem, NoteSection } from '@/types/note';
import { fetchNoteById } from '@/services/notesService';
import { useBookmarks } from '@/context/BookmarkContext';
import { useAuth } from '@/context/AuthContext';
import { useCurriculumConfig } from '@/services/curriculumService';
import { Sidebar } from '@/components/Sidebar';
import { MobileTableOfContents } from '@/components/TableOfContents';
import { RightSidebar } from '@/components/RightSidebar';
import { MarkdownViewer } from '@/components/MarkdownViewer';
import {
  IsolatedLectureFrame,
  IsolatedLectureFrameHandle,
} from '@/features/lecture-bridge/IsolatedLectureFrame';
import { LectureOutlineItem } from '@sst/lecture-bridge';
import { SelectionToolbar } from '@/features/annotations/SelectionToolbar';
import { NoteSkeleton } from '@/components/NoteSkeleton';
import { CommentSection } from '@/components/CommentSection';
import { QuizSection } from '@/components/QuizSection';
import {
  Bookmark as BookmarkIcon,
  CheckCircle,
  Share2,
  Calendar,
  Tag,
  BookOpen,
  PanelLeftOpen,
  Check,
  Lock,
  AlertTriangle,
  RotateCcw,
  HelpCircle,
  ArrowLeft,
  ArrowRight,
  AlignJustify,
  AlignLeft,
  FileEdit,
  Target,
  ListChecks,
  LogIn,
} from 'lucide-react';
import { toast } from 'sonner';
import { recordRecentLecture } from '@/shared/lib/recentLectures';
import { useReaderAnnotations } from './useReaderAnnotations';

interface ReaderPageProps {
  notesIndex: NoteIndexItem[];
  isMobileOpen: boolean;
  onCloseMobile: () => void;
}

type LoadErrorKind = 'locked' | 'not_found' | 'auth' | 'transient' | null;

export const ReaderPage: React.FC<ReaderPageProps> = ({
  notesIndex,
  isMobileOpen,
  onCloseMobile,
}) => {
  const { termId, subjectCode, noteId } = useParams<{
    termId: string;
    subjectCode: string;
    noteId: string;
  }>();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get('tab');
  const activeTab: 'notes' | 'quiz' = tabParam === 'quiz' ? 'quiz' : 'notes';

  const handleTabChange = (tab: 'notes' | 'quiz') => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (tab === 'notes') {
        next.delete('tab');
      } else {
        next.set('tab', 'quiz');
      }
      return next;
    });
  };

  const [currentNote, setCurrentNote] = useState<Note | null>(null);
  const [htmlOutline, setHtmlOutline] = useState<LectureOutlineItem[]>([]);
  const [htmlActiveSectionId, setHtmlActiveSectionId] = useState<string>('');
  const isolatedFrameRef = useRef<IsolatedLectureFrameHandle | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadErrorKind, setLoadErrorKind] = useState<LoadErrorKind>(null);
  const activeRequestIdRef = useRef<number>(0);
  const [isZenMode, setIsZenMode] = useState<boolean>(false);
  const [linkCopied, setLinkCopied] = useState<boolean>(false);
  const [density, setDensity] = useState<'compact' | 'comfortable'>(() => {
    try {
      const saved = localStorage.getItem('sst_reader_density');
      return saved === 'comfortable' ? 'comfortable' : 'compact';
    } catch {
      return 'compact';
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem('sst_reader_density', density);
    } catch {
      // Ignore storage write errors
    }
  }, [density]);

  // Keyboard shortcut: Alt+Shift+F toggles Focus/Zen mode (WCAG 2.1.4 safe)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey) return;
      if (!e.altKey || !e.shiftKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable)
      ) {
        return;
      }
      if (e.key.toLowerCase() === 'f') {
        e.preventDefault();
        setIsZenMode((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const { isBookmarked, toggleBookmark } = useBookmarks();
  const { user } = useAuth();
  const { total_terms: totalTerms } = useCurriculumConfig();

  const {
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
  } = useReaderAnnotations({
    userId: user?.user_id,
    currentNote,
    htmlOutline,
    targetAnnotationId: searchParams.get('annotationId'),
    isolatedFrameRef,
  });

  useEffect(() => {
    if (user?.user_id && currentNote?.note_id) {
      recordRecentLecture(user.user_id, currentNote);
    }
  }, [user?.user_id, currentNote]);

  const isPrivileged = user?.role === 'admin' || user?.role === 'moderator' || user?.is_special;
  const maxAllowedTerm = isPrivileged ? totalTerms : (user?.max_allowed_term ?? totalTerms);
  const requestedTermNum = parseInt(termId?.replace(/\D/g, '') || '0', 10);
  const isTermLocked = requestedTermNum > 0 && requestedTermNum > maxAllowedTerm;

  // Normalize term format from URL (defaults to student's active term)
  const currentTermFormatted = termId
    ? termId
        .split('-')
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
        .join(' ')
    : user?.active_term
      ? `Term ${user.active_term}`
      : 'Term 1';

  // Dynamic quick-jump groups for empty / not-found fallback
  const quickJumpGroups = useMemo(() => {
    const groups = new Map<
      string,
      { term: string; subject: string; count: number; firstNote: NoteIndexItem }
    >();
    notesIndex.forEach((n) => {
      const tNum = parseInt(n.term.replace(/\D/g, '') || '0', 10);
      if (tNum > maxAllowedTerm) return;
      const key = `${n.term.toLowerCase()}::${n.subject_code.toLowerCase()}`;
      const existing = groups.get(key);
      if (existing) {
        existing.count += 1;
      } else {
        groups.set(key, {
          term: n.term,
          subject: n.subject_code,
          count: 1,
          firstNote: n,
        });
      }
    });
    return Array.from(groups.values()).slice(0, 4);
  }, [notesIndex, maxAllowedTerm]);

  // Handle Term change from Sidebar
  const handleSelectTerm = (selectedTerm: string) => {
    const termNum = parseInt(selectedTerm.replace(/\D/g, '') || '0', 10);
    if (termNum > maxAllowedTerm) {
      toast.error(`Term ${termNum} is locked for your academic year.`);
      return;
    }

    const slug = selectedTerm.toLowerCase().replace(/\s+/g, '-');
    const firstNoteInTerm = notesIndex.find(
      (n) => n.term.toLowerCase() === selectedTerm.toLowerCase()
    );

    if (firstNoteInTerm) {
      navigate(
        `/term/${slug}/${firstNoteInTerm.subject_code.toLowerCase()}/${firstNoteInTerm.note_id}`
      );
    } else {
      navigate(`/term/${slug}`);
    }
  };

  // Auto-resolve valid note if noteId is missing or literally 'index'
  useEffect(() => {
    if (isTermLocked) {
      activeRequestIdRef.current += 1;
      setCurrentNote(null);
      setHtmlOutline([]);
      setHtmlActiveSectionId('');
      setLoadError(null);
      setLoadErrorKind(null);
      setLoading(false);
      return;
    }

    if (!noteId || noteId === 'index') {
      if (notesIndex.length === 0) {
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
        setHtmlOutline([]);
        setLoadError(null);
        setLoadErrorKind(null);
        setLoading(false);
      }
    }
  }, [noteId, notesIndex, currentTermFormatted, navigate, isTermLocked]);

  const loadNote = (id: string) => {
    const requestId = ++activeRequestIdRef.current;
    setLoading(true);
    setLoadError(null);
    setLoadErrorKind(null);
    setHtmlOutline([]);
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
  };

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
  }, [noteId, isTermLocked, termId, subjectCode, navigate]);

  const bookmarked = noteId ? isBookmarked(noteId) : false;

  const handleCopyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setLinkCopied(true);
      toast.success('Note URL copied to clipboard');
      setTimeout(() => setLinkCopied(false), 2000);
    } catch {
      toast.error('Failed to copy link');
    }
  };

  const outlineSections: NoteSection[] = useMemo(() => {
    if (!currentNote) return [];
    if (currentNote.content_format === 'html_package') {
      return htmlOutline.map((item) => ({
        section_id: item.sectionId,
        heading: item.title,
        body: '',
        citations: [],
      }));
    }
    return currentNote.sections || [];
  }, [currentNote, htmlOutline]);

  const isHtmlPackage = currentNote?.content_format === 'html_package';
  const showRightSidebar =
    Boolean(currentNote) &&
    activeTab === 'notes' &&
    !isTermLocked &&
    !loading &&
    !loadError &&
    loadErrorKind === null;

  return (
    <div className="flex w-full min-h-[calc(100vh-3.5rem)] bg-white dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 transition-colors">
      {/* 1. Left Island: Navigation (w-80) */}
      <Sidebar
        notes={notesIndex}
        currentTerm={currentTermFormatted}
        onSelectTerm={handleSelectTerm}
        activeSubjectCode={subjectCode?.toUpperCase()}
        activeNoteId={noteId}
        isZenMode={isZenMode}
        onToggleZenMode={() => setIsZenMode((prev) => !prev)}
        isMobileOpen={isMobileOpen}
        onCloseMobile={onCloseMobile}
      />

      {/* 2. Center Island: Reading Workspace */}
      <section aria-label="Lecture reading workspace" className="flex-1 min-w-0 flex flex-col items-center px-3 sm:px-5 py-4 overflow-y-auto">
        {/* Zen Mode un-collapse button (when collapsed on desktop) */}
        {isZenMode && (
          <button
            onClick={() => setIsZenMode(false)}
            className="fixed top-[4.25rem] left-3 sm:left-5 z-30 flex items-center gap-2 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white/90 dark:bg-zinc-900/90 backdrop-blur-md hover:bg-zinc-100 dark:hover:bg-zinc-800 text-xs text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm"
            title="Show Navigation Sidebar (Alt+Shift+F)"
            aria-label="Show navigation sidebar (Alt+Shift+F)"
          >
            <PanelLeftOpen className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
            <span>Show Navigation</span>
          </button>
        )}

        <div className="w-full max-w-[1280px]">
          {isTermLocked || loadErrorKind === 'locked' ? (
            <div className="py-24 text-center space-y-4">
              <div className="w-14 h-14 rounded-2xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center mx-auto text-amber-500 shadow-inner">
                <Lock className="w-7 h-7" />
              </div>
              <h2 className="text-2xl font-bold text-zinc-900 dark:text-zinc-100">
                Access Restricted: {currentTermFormatted}
              </h2>
              <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
                {loadError || (
                  <>
                    This term is outside your current academic year (Year {user?.year_of_study || 1}
                    {user?.batch_year ? `, Batch '${String(user.batch_year).slice(2)}` : ''}).
                    You can only access terms in your current and previous years (up to{' '}
                    <span className="text-zinc-900 dark:text-zinc-200 font-semibold">
                      Term {maxAllowedTerm}
                    </span>
                    ).
                  </>
                )}
              </p>
              <div className="pt-2">
                <button
                  type="button"
                  onClick={() => navigate('/terms')}
                  className="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors shadow-lg shadow-blue-500/20"
                >
                  Return to Allowed Terms
                </button>
              </div>
            </div>
          ) : loading ? (
            <NoteSkeleton />
          ) : loadErrorKind === 'auth' ? (
            <div className="py-24 text-center space-y-4">
              <div className="w-12 h-12 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-center mx-auto text-amber-500">
                <LogIn className="w-6 h-6" />
              </div>
              <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">
                Session Sign-In Required
              </h2>
              <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
                {loadError}
              </p>
              <div className="flex items-center justify-center gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => navigate('/login', { state: { from: location } })}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors"
                >
                  <LogIn className="w-3.5 h-3.5" />
                  <span>Sign In</span>
                </button>
              </div>
            </div>
          ) : loadError ? (
            <div className="py-24 text-center space-y-4">
              <div className="w-12 h-12 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-center justify-center mx-auto text-rose-500">
                <AlertTriangle className="w-6 h-6" />
              </div>
              <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">
                Unable to Load Lecture Note
              </h2>
              <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
                {loadError}
              </p>
              <div className="flex items-center justify-center gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => noteId && loadNote(noteId)}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors shadow-lg shadow-blue-500/20"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Retry Note</span>
                </button>
                <button
                  type="button"
                  onClick={() => navigate('/terms')}
                  className="px-4 py-2 rounded-lg bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 hover:bg-zinc-200 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors"
                >
                  Browse Terms
                </button>
              </div>
            </div>
          ) : !currentNote ? (
            <div className="py-24 text-center space-y-5">
              <div className="w-14 h-14 rounded-2xl bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 flex items-center justify-center mx-auto text-zinc-500 dark:text-zinc-300 shadow-inner">
                <BookOpen className="w-7 h-7" />
              </div>
              <div className="space-y-1.5">
                <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">
                  {noteId && noteId !== 'index' ? 'Note Not Found' : `${currentTermFormatted} Curriculum`}
                </h2>
                <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto leading-relaxed">
                  {noteId && noteId !== 'index'
                    ? `The requested note ID "${noteId}" is not available in ${currentTermFormatted}.`
                    : `No approved lecture notes are currently published for ${currentTermFormatted}. Select an active term below to start studying.`}
                </p>
              </div>

              {/* Dynamic Quick Jump to Available Courses */}
              <div className="pt-2 flex flex-col items-center gap-3 max-w-lg mx-auto">
                {quickJumpGroups.length > 0 && (
                  <>
                    <span className="text-[11px] text-zinc-600 dark:text-zinc-400 uppercase tracking-wider font-semibold">
                      Published Course Curricula
                    </span>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full">
                      {quickJumpGroups.map((group) => {
                        const slug = group.term.toLowerCase().replace(/\s+/g, '-');
                        return (
                          <button
                            key={`${group.term}-${group.subject}`}
                            type="button"
                            onClick={() =>
                              navigate(
                                `/term/${slug}/${group.subject.toLowerCase()}/${group.firstNote.note_id}`
                              )
                            }
                            className="flex items-center justify-between p-3 rounded-xl bg-blue-50 hover:bg-blue-100 dark:bg-blue-600/10 dark:hover:bg-blue-600/20 border border-blue-200 dark:border-blue-500/30 text-left transition-all group"
                          >
                            <div>
                              <div className="text-xs font-semibold text-blue-800 dark:text-blue-300">
                                {group.term} • {group.subject}
                              </div>
                              <div className="text-[11px] text-zinc-600 dark:text-zinc-400">
                                {group.count} {group.count === 1 ? 'lecture' : 'lectures'}
                              </div>
                            </div>
                            <ArrowRight className="w-4 h-4 text-blue-600 dark:text-blue-400 group-hover:translate-x-0.5 transition-transform shrink-0 ml-2" />
                          </button>
                        );
                      })}
                    </div>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => navigate('/terms')}
                  className="mt-1 text-xs text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 transition-colors flex items-center gap-1.5"
                >
                  <span>Browse all {totalTerms} terms in Curriculum Hub</span>
                  <ArrowRight className="w-3 h-3" />
                </button>
              </div>
            </div>
          ) : (
            <article className="space-y-8">
              {/* Mobile Table of Contents Accordion (visible only in Notes mode) */}
              {outlineSections.length > 0 && activeTab === 'notes' && (
                <MobileTableOfContents
                  sections={outlineSections}
                  onNavigateSection={
                    isHtmlPackage
                      ? (sectionId) => isolatedFrameRef.current?.navigateToSection(sectionId)
                      : undefined
                  }
                />
              )}

              {/* Tab 1: Topic Quiz View */}
              {activeTab === 'quiz' && (
                currentNote.quiz ? (
                  <QuizSection
                    quiz={currentNote.quiz}
                    noteId={currentNote.note_id}
                    onSwitchToNotes={() => handleTabChange('notes')}
                  />
                ) : (
                  <div className="py-16 text-center space-y-4 border border-[var(--border-subtle)] rounded-2xl bg-[var(--bg-surface)]">
                    <div className="w-12 h-12 rounded-xl bg-purple-500/10 border border-purple-500/20 flex items-center justify-center mx-auto text-purple-600 dark:text-purple-400">
                      <HelpCircle className="w-6 h-6" />
                    </div>
                    <h3 className="text-lg font-bold text-zinc-900 dark:text-zinc-100">Topic Quiz Coming Soon</h3>
                    <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto">
                      Practice questions for this lecture are currently being reviewed.
                    </p>
                    <button
                      onClick={() => handleTabChange('notes')}
                      className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors"
                    >
                      Return to Lecture Notes
                    </button>
                  </div>
                )
              )}

              {/* Tab 2: Notes & Markdown View */}
              {activeTab === 'notes' && (
                <>
                  {/* Note Header Metadata & Badges */}
                  {isHtmlPackage ? (
                    <>
                      <h1 className="sr-only">{currentNote.topic_title}</h1>
                      <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span className="px-2 py-0.5 rounded-md font-mono font-bold bg-blue-500/10 text-blue-700 dark:text-blue-400 border border-blue-500/20">
                            {currentNote.subject_code}
                          </span>
                          <span className="px-2 py-0.5 rounded-md bg-zinc-100 dark:bg-white/5 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-white/10 font-mono">
                            {currentNote.term}
                          </span>
                          {currentNote.last_updated && (
                            <span className="hidden sm:inline-flex items-center gap-1.5 text-zinc-500 dark:text-zinc-400 font-mono pl-1">
                              <Calendar className="w-3.5 h-3.5 text-zinc-400" />
                              <span>{currentNote.last_updated.slice(0, 10)}</span>
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            onClick={() => toggleBookmark(currentNote.note_id, currentNote.topic_title)}
                            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-xs font-medium transition-all ${bookmarked
                              ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20'
                              : 'border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-zinc-700 dark:text-zinc-300'
                              }`}
                          >
                            <BookmarkIcon
                              className={`w-3.5 h-3.5 ${bookmarked ? 'fill-amber-500 dark:fill-amber-400 text-amber-500 dark:text-amber-400' : ''}`}
                            />
                            <span>{bookmarked ? 'Bookmarked' : 'Bookmark'}</span>
                          </button>

                          {(user?.role === 'admin' || user?.role === 'moderator') && (
                            <button
                              onClick={() => navigate(`/studio/${currentNote.note_id}`)}
                              className="flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors"
                              title="Edit this lecture in Note Studio"
                            >
                              <FileEdit className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
                              <span>Edit Lecture</span>
                            </button>
                          )}

                          <button
                            onClick={handleCopyLink}
                            className="flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs text-zinc-700 dark:text-zinc-300 transition-colors"
                            title="Copy link to note"
                          >
                            {linkCopied ? (
                              <>
                                <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                                <span className="text-emerald-600 dark:text-emerald-400">Copied!</span>
                              </>
                            ) : (
                              <>
                                <Share2 className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
                                <span>Share</span>
                              </>
                            )}
                          </button>
                        </div>
                      </div>
                    </>
                  ) : (
                    <div className="space-y-4 border-b border-zinc-200 dark:border-white/[0.08] pb-6">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="px-2.5 py-0.5 rounded-md font-mono font-bold bg-blue-500/10 text-blue-700 dark:text-blue-400 border border-blue-500/20">
                          {currentNote.subject_code}
                        </span>
                        <span className="px-2.5 py-0.5 rounded-md bg-zinc-100 dark:bg-white/5 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-white/10 font-mono">
                          {currentNote.term}
                        </span>
                      </div>

                      <h1
                        className={`${
                          density === 'compact' ? 'text-2xl sm:text-3xl' : 'text-3xl sm:text-4xl'
                        } font-semibold tracking-tight leading-snug pt-1 text-zinc-900 dark:text-zinc-100 transition-all`}
                      >
                        {currentNote.topic_title}
                      </h1>

                      {/* Summary Abstract */}
                      <p
                        className={`${
                          density === 'compact' ? 'text-sm p-3' : 'text-base p-4'
                        } text-zinc-700 dark:text-zinc-300 leading-relaxed bg-zinc-50 dark:bg-white/[0.02] border border-zinc-200 dark:border-white/[0.06] rounded-xl shadow-sm dark:shadow-none transition-all`}
                      >
                        {currentNote.summary}
                      </p>

                      {/* Action Bar: Bookmark, Share & Density Toggle */}
                      <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => toggleBookmark(currentNote.note_id, currentNote.topic_title)}
                            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg border text-xs font-medium transition-all shadow-sm dark:shadow-none ${bookmarked
                              ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 shadow-sm'
                              : 'border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-zinc-700 dark:text-zinc-300'
                              }`}
                          >
                            <BookmarkIcon
                              className={`w-4 h-4 ${bookmarked ? 'fill-amber-500 dark:fill-amber-400 text-amber-500 dark:text-amber-400' : ''}`}
                            />
                            <span>{bookmarked ? 'Bookmarked' : 'Bookmark Note'}</span>
                          </button>

                          {(user?.role === 'admin' || user?.role === 'moderator') && (
                            <button
                              onClick={() => navigate(`/studio/${currentNote.note_id}`)}
                              className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm dark:shadow-none"
                              title="Edit this lecture in Note Studio"
                            >
                              <FileEdit className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
                              <span>Edit Lecture</span>
                            </button>
                          )}

                          <button
                            onClick={handleCopyLink}
                            className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/5 hover:bg-zinc-50 dark:hover:bg-white/10 text-xs text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm dark:shadow-none"
                            title="Copy link to note"
                          >
                            {linkCopied ? (
                              <>
                                <Check className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                                <span className="text-emerald-600 dark:text-emerald-400">Copied!</span>
                              </>
                            ) : (
                              <>
                                <Share2 className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
                                <span>Share</span>
                              </>
                            )}
                          </button>
                        </div>

                        <div className="flex items-center gap-3">
                          <div className="flex items-center p-0.5 rounded-lg bg-zinc-100 dark:bg-white/[0.04] border border-zinc-200 dark:border-white/10 text-xs shadow-sm">
                            <button
                              onClick={() => setDensity('compact')}
                              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition-all ${
                                density === 'compact'
                                  ? 'bg-blue-600/15 dark:bg-blue-600/25 text-blue-700 dark:text-blue-400 border border-blue-500/30 font-semibold shadow-sm'
                                  : 'text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
                              }`}
                              title="Compact density: tighter line height & spacing to read more content at once"
                              aria-label="Compact reading density"
                            >
                              <AlignJustify className="w-3.5 h-3.5" />
                              <span>Compact</span>
                            </button>
                            <button
                              onClick={() => setDensity('comfortable')}
                              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition-all ${
                                density === 'comfortable'
                                  ? 'bg-white dark:bg-white/10 text-zinc-900 dark:text-zinc-100 font-semibold shadow-sm'
                                  : 'text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
                              }`}
                              title="Comfortable density: standard relaxed reading spacing"
                              aria-label="Comfortable reading density"
                            >
                              <AlignLeft className="w-3.5 h-3.5" />
                              <span>Comfortable</span>
                            </button>
                          </div>

                          <div className="hidden sm:flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400 font-mono">
                            <Calendar className="w-3.5 h-3.5 text-zinc-400" />
                            <span>Updated {currentNote.last_updated}</span>
                          </div>
                        </div>
                      </div>

                      {/* Tags */}
                      {currentNote.tags && currentNote.tags.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-1">
                          <Tag className="w-3.5 h-3.5 text-zinc-400 mr-1" />
                          {currentNote.tags.map((tag) => (
                            <span
                              key={tag}
                              className="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-100 dark:bg-white/[0.04] text-zinc-600 dark:text-zinc-400 border border-zinc-200 dark:border-white/[0.06]"
                            >
                              #{tag}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Prerequisites & Learning Objectives */}
                  {((currentNote.prerequisites && currentNote.prerequisites.length > 0) ||
                    (currentNote.learning_objectives && currentNote.learning_objectives.length > 0)) && (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      {currentNote.prerequisites && currentNote.prerequisites.length > 0 && (
                        <div className="p-4 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50/70 dark:bg-white/[0.02] space-y-2">
                          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5">
                            <ListChecks className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
                            <span>Prerequisites</span>
                          </h2>
                          <ul className="space-y-1 text-xs text-zinc-700 dark:text-zinc-300">
                            {currentNote.prerequisites.map((pre, i) => (
                              <li key={i} className="flex items-start gap-2">
                                <span className="text-amber-600 dark:text-amber-400 font-bold">•</span>
                                <span>{pre}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {currentNote.learning_objectives && currentNote.learning_objectives.length > 0 && (
                        <div className="p-4 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50/70 dark:bg-white/[0.02] space-y-2">
                          <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5">
                            <Target className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                            <span>Learning Objectives</span>
                          </h2>
                          <ul className="space-y-1 text-xs text-zinc-700 dark:text-zinc-300">
                            {currentNote.learning_objectives.map((obj, i) => (
                              <li key={i} className="flex items-start gap-2">
                                <span className="text-blue-600 dark:text-blue-400 font-bold">•</span>
                                <span>{obj}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Note Content: Isolated HTML Package or Legacy Markdown */}
                  {isHtmlPackage ? (
                    <IsolatedLectureFrame
                      ref={isolatedFrameRef}
                      noteId={currentNote.note_id}
                      title={currentNote.topic_title}
                      version={currentNote.html_package?.current_version}
                      onOutlineChange={setHtmlOutline}
                      onActiveSectionChange={setHtmlActiveSectionId}
                      onSelection={handleSelection}
                      onHighlightClick={handleHighlightClick}
                      onHighlightHover={handleHighlightHover}
                      onHighlightHoverEnd={scheduleHoverClose}
                      onHighlightsRestored={(_anchoredIds, detachedIds) => {
                        setDetachedAnnotationIds(new Set(detachedIds));
                      }}
                    />
                  ) : (
                    <div className={density === 'compact' ? 'space-y-6' : 'space-y-12'}>
                      {currentNote.sections.map((section, idx) => (
                        <section
                          key={section.section_id}
                          id={section.section_id}
                          className="scroll-mt-20 pt-2"
                        >
                          <h2
                            className={`${
                              density === 'compact'
                                ? 'text-xl font-bold mb-3 pb-1.5'
                                : 'text-2xl font-bold mb-4 pb-2'
                            } tracking-tight text-zinc-900 dark:text-zinc-100 border-b border-zinc-200 dark:border-white/[0.08] flex items-center gap-3 transition-all`}
                          >
                            <span className="text-xs font-mono text-blue-600 dark:text-blue-400 bg-blue-500/10 px-2 py-0.5 rounded border border-blue-500/20">
                              {String(idx + 1).padStart(2, '0')}
                            </span>
                            <span>{section.heading}</span>
                          </h2>

                          <MarkdownViewer content={section.body} isCompact={density === 'compact'} />

                          {section.citations && section.citations.length > 0 && (
                            <div
                              className={`${
                                density === 'compact' ? 'mt-3 pt-2' : 'mt-4 pt-3'
                              } border-t border-zinc-200 dark:border-white/[0.04] text-xs text-zinc-500`}
                            >
                              <span className="font-semibold text-zinc-700 dark:text-zinc-400 mr-2">Citations:</span>
                              {section.citations.join('; ')}
                            </div>
                          )}
                        </section>
                      ))}
                    </div>
                  )}

                  {/* Key Takeaways Bottom Card */}
                  {currentNote.key_takeaways && currentNote.key_takeaways.length > 0 && (
                    <div
                      className={`${
                        density === 'compact' ? 'mt-8 p-4 space-y-2.5' : 'mt-12 p-6 space-y-3'
                      } rounded-xl border border-blue-500/30 bg-blue-50/50 dark:bg-blue-500/[0.03] transition-all`}
                    >
                      <h3 className="text-base font-semibold text-blue-700 dark:text-blue-400 flex items-center gap-2">
                        <CheckCircle className="w-4 h-4" />
                        Key Takeaways
                      </h3>
                      <ul className="space-y-2 text-sm text-zinc-700 dark:text-zinc-300">
                        {currentNote.key_takeaways.map((takeaway, i) => (
                          <li key={i} className="flex items-start gap-2">
                            <span className="text-blue-500 font-bold">•</span>
                            <span>{takeaway}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Previous / Next Lecture Navigation */}
                  {(() => {
                    const siblingNotes = notesIndex.filter(
                      (n) =>
                        n.term.toLowerCase() === currentNote.term.toLowerCase() &&
                        n.subject_code.toLowerCase() === currentNote.subject_code.toLowerCase()
                    );
                    const idx = siblingNotes.findIndex((n) => n.note_id === currentNote.note_id);
                    const prevNote = idx > 0 ? siblingNotes[idx - 1] : null;
                    const nextNote =
                      idx >= 0 && idx < siblingNotes.length - 1 ? siblingNotes[idx + 1] : null;

                    if (!prevNote && !nextNote) return null;

                    const toPath = (n: NoteIndexItem) =>
                      `/term/${n.term.toLowerCase().replace(/\s+/g, '-')}/${n.subject_code.toLowerCase()}/${n.note_id}`;

                    return (
                      <nav
                        aria-label="Lecture pagination"
                        className="pt-6 mt-6 border-t border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 gap-3"
                      >
                        {prevNote ? (
                          <button
                            type="button"
                            onClick={() => navigate(toPath(prevNote))}
                            className="flex items-center gap-3 p-3.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] text-left transition-colors"
                          >
                            <ArrowLeft className="w-4 h-4 text-[var(--text-muted)] shrink-0" />
                            <div className="min-w-0">
                              <div className="text-[11px] font-mono text-[var(--text-muted)]">Previous</div>
                              <div className="text-xs font-medium text-[var(--text-primary)] truncate">
                                {prevNote.topic_title}
                              </div>
                            </div>
                          </button>
                        ) : (
                          <div />
                        )}
                        {nextNote && (
                          <button
                            type="button"
                            onClick={() => navigate(toPath(nextNote))}
                            className="flex items-center justify-end gap-3 p-3.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] text-right transition-colors"
                          >
                            <div className="min-w-0">
                              <div className="text-[11px] font-mono text-[var(--text-muted)]">Next</div>
                              <div className="text-xs font-medium text-[var(--text-primary)] truncate">
                                {nextNote.topic_title}
                              </div>
                            </div>
                            <ArrowRight className="w-4 h-4 text-[var(--text-muted)] shrink-0" />
                          </button>
                        )}
                      </nav>
                    );
                  })()}

                  {/* Real-Time Comment Section */}
                  <div id="discussions">
                    <CommentSection noteId={currentNote.note_id} />
                  </div>
                </>
              )}
            </article>
          )}
        </div>
      </section>

      {/* 3. Right Island: Outline & Highlights */}
      {showRightSidebar && currentNote && (
        <RightSidebar
          noteId={currentNote.note_id}
          sections={outlineSections}
          externalActiveSectionId={isHtmlPackage ? htmlActiveSectionId : undefined}
          onNavigateSection={
            isHtmlPackage
              ? (sectionId) => isolatedFrameRef.current?.navigateToSection(sectionId)
              : undefined
          }
          annotations={isHtmlPackage ? annotations : undefined}
          detachedAnnotationIds={detachedAnnotationIds}
          onJumpAnnotation={(ann) => isolatedFrameRef.current?.jumpToAnnotation(ann.id)}
          onEditAnnotation={openAnnotationEditor}
          onDeleteAnnotation={handleDeleteAnnotation}
        />
      )}

      {/* Contextual Selection / Edit Annotation Toolbar */}
      {(pendingSelection || editingAnnotation) && (
        <SelectionToolbar
          mode={editingAnnotation ? 'edit' : 'create'}
          selectedText={
            editingAnnotation
              ? editingAnnotation.selected_text
              : pendingSelection?.selectedText || ''
          }
          initialAnnotation={editingAnnotation}
          collections={collections}
          anchorRect={toolbarRect}
          onMouseEnter={cancelHoverClose}
          onMouseLeave={scheduleHoverClose}
          onInteract={lockToolbar}
          onCreate={handleCreateAnnotation}
          onUpdate={handleUpdateAnnotation}
          onDelete={handleDeleteAnnotation}
          onClose={closeToolbar}
        />
      )}
    </div>
  );
};
export default ReaderPage;
