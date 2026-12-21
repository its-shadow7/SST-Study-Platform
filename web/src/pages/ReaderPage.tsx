import React, { Suspense, lazy, useState, useEffect, useRef, useMemo, useCallback } from 'react';
import { useParams, useNavigate, useSearchParams, useLocation } from 'react-router-dom';
import { NoteIndexItem, NoteSection } from '@/types/note';
import { useBookmarks } from '@/context/BookmarkContext';
import { useAuth } from '@/context/AuthContext';
import { useCurriculumConfig } from '@/services/curriculumService';
import { Sidebar } from '@/components/Sidebar';
import { MobileTableOfContents } from '@/components/TableOfContents';
import { RightSidebar } from '@/components/RightSidebar';
import {
  IsolatedLectureFrame,
  IsolatedLectureFrameHandle,
} from '@/features/lecture-bridge/IsolatedLectureFrame';
import { LectureOutlineItem } from '@sst/lecture-bridge';
import { SelectionToolbar } from '@/features/annotations/SelectionToolbar';
import { HighlightsPanel } from '@/features/annotations/HighlightsPanel';
import { NoteSkeleton } from '@/components/NoteSkeleton';
import { Skeleton } from '@/shared/ui';
import {
  CheckCircle,
  ChevronDown,
  HelpCircle,
  Highlighter,
  ListChecks,
  PanelLeftOpen,
  Target,
} from 'lucide-react';
import { toast } from 'sonner';
import { recordRecentLecture } from '@/shared/lib/recentLectures';
import { useReaderAnnotations } from './useReaderAnnotations';
import { useReaderNote } from './reader/useReaderNote';
import {
  QuickJumpGroup,
  ReaderAuthRequiredView,
  ReaderEmptyView,
  ReaderErrorView,
  ReaderLockedView,
} from './reader/ReaderStateViews';
import { ReaderHeader } from './reader/ReaderHeader';
import { LecturePagination } from './reader/LecturePagination';

const MarkdownViewer = lazy(() =>
  import('@/components/MarkdownViewer').then((m) => ({ default: m.MarkdownViewer }))
);
const QuizSection = lazy(() =>
  import('@/components/QuizSection').then((m) => ({ default: m.QuizSection }))
);
const CommentSection = lazy(() =>
  import('@/components/CommentSection').then((m) => ({ default: m.CommentSection }))
);

interface ReaderPageProps {
  notesIndex: NoteIndexItem[];
  indexLoading?: boolean;
  isMobileOpen: boolean;
  onCloseMobile: () => void;
}

export const ReaderPage: React.FC<ReaderPageProps> = ({
  notesIndex,
  indexLoading = false,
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
  const activeTab: 'notes' | 'quiz' = searchParams.get('tab') === 'quiz' ? 'quiz' : 'notes';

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

  const [htmlOutline, setHtmlOutline] = useState<LectureOutlineItem[]>([]);
  const [htmlActiveSectionId, setHtmlActiveSectionId] = useState<string>('');
  const [frameReadyEpoch, setFrameReadyEpoch] = useState<number>(0);
  const [mobileHighlightsOpen, setMobileHighlightsOpen] = useState<boolean>(false);
  const isolatedFrameRef = useRef<IsolatedLectureFrameHandle | null>(null);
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

  const isPrivileged = user?.role === 'admin' || user?.role === 'moderator' || user?.is_special;
  const isStaff = user?.role === 'admin' || user?.role === 'moderator';
  const maxAllowedTerm = isPrivileged ? totalTerms : (user?.max_allowed_term ?? totalTerms);
  const requestedTermNum = parseInt(termId?.replace(/\D/g, '') || '0', 10);
  const isTermLocked = requestedTermNum > 0 && requestedTermNum > maxAllowedTerm;

  const currentTermFormatted = termId
    ? termId
        .split('-')
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
        .join(' ')
    : user?.active_term
      ? `Term ${user.active_term}`
      : 'Term 1';

  const resetHtmlState = useCallback(() => {
    setHtmlOutline([]);
    setHtmlActiveSectionId('');
    setMobileHighlightsOpen(false);
  }, []);

  const { currentNote, loading, loadError, loadErrorKind, loadNote } = useReaderNote({
    termId,
    subjectCode,
    noteId,
    notesIndex,
    indexLoading,
    currentTermFormatted,
    isTermLocked,
    onResetHtmlState: resetHtmlState,
  });

  const {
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
  } = useReaderAnnotations({
    userId: user?.user_id,
    currentNote,
    htmlOutline,
    frameReadyEpoch,
    targetAnnotationId: searchParams.get('annotationId'),
    isolatedFrameRef,
  });

  useEffect(() => {
    if (user?.user_id && currentNote?.note_id) {
      recordRecentLecture(user.user_id, currentNote);
    }
  }, [user?.user_id, currentNote]);

  const quickJumpGroups = useMemo<QuickJumpGroup[]>(() => {
    const groups = new Map<string, QuickJumpGroup>();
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
  const hasQuizQuestions = Boolean(currentNote?.quiz?.questions && currentNote.quiz.questions.length > 0);
  const showRightSidebar =
    Boolean(currentNote) &&
    activeTab === 'notes' &&
    !isTermLocked &&
    !loading &&
    !loadError &&
    loadErrorKind === null;

  return (
    <div className="flex w-full min-h-[calc(100vh-3.5rem)] bg-white dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 transition-colors">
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

      <section
        aria-label="Lecture reading workspace"
        className="flex-1 min-w-0 flex flex-col items-center px-3 sm:px-5 py-4 overflow-y-auto"
      >
        {isZenMode && (
          <button
            type="button"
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
            <ReaderLockedView
              currentTermFormatted={currentTermFormatted}
              loadError={loadError}
              yearOfStudy={user?.year_of_study}
              batchYear={user?.batch_year}
              maxAllowedTerm={maxAllowedTerm}
              onReturnToTerms={() => navigate('/terms')}
            />
          ) : loading ? (
            <NoteSkeleton />
          ) : loadErrorKind === 'auth' ? (
            <ReaderAuthRequiredView
              loadError={loadError}
              location={location}
              onSignIn={(from) => navigate('/login', { state: { from } })}
            />
          ) : loadError ? (
            <ReaderErrorView
              loadError={loadError}
              onRetry={() => noteId && loadNote(noteId)}
              onBrowseTerms={() => navigate('/terms')}
            />
          ) : !currentNote ? (
            <ReaderEmptyView
              noteId={noteId}
              currentTermFormatted={currentTermFormatted}
              quickJumpGroups={quickJumpGroups}
              totalTerms={totalTerms}
              onJumpToGroup={(group) => {
                const slug = group.term.toLowerCase().replace(/\s+/g, '-');
                navigate(`/term/${slug}/${group.subject.toLowerCase()}/${group.firstNote.note_id}`);
              }}
              onBrowseTerms={() => navigate('/terms')}
            />
          ) : (
            <article className="space-y-8">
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

              {/* Mobile / Tablet Highlights Accordion for HTML Lectures */}
              {isHtmlPackage && activeTab === 'notes' && (
                <div className="xl:hidden w-full mb-4">
                  <div className="border border-zinc-200 dark:border-white/10 rounded-xl bg-white dark:bg-white/[0.02] overflow-hidden shadow-sm dark:shadow-none">
                    <button
                      type="button"
                      aria-expanded={mobileHighlightsOpen}
                      aria-label="Toggle mobile highlights panel"
                      onClick={() => setMobileHighlightsOpen((prev) => !prev)}
                      className="w-full px-4 py-2.5 flex items-center justify-between text-xs text-zinc-700 dark:text-zinc-300 hover:text-zinc-900 dark:hover:text-white transition-colors"
                    >
                      <div className="flex items-center gap-2">
                        <Highlighter className="w-3.5 h-3.5 text-amber-500 shrink-0" />
                        <span className="font-semibold text-zinc-500 dark:text-zinc-400 uppercase tracking-wider text-[10px]">
                          Highlights &amp; Notes
                        </span>
                        <span className="text-[10px] font-mono bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-transparent px-1.5 py-0.5 rounded">
                          {annotations.length}
                        </span>
                      </div>
                      <ChevronDown
                        className={`w-3.5 h-3.5 transition-transform duration-200 ${
                          mobileHighlightsOpen ? 'rotate-180' : ''
                        }`}
                      />
                    </button>
                    {mobileHighlightsOpen && (
                      <div className="border-t border-zinc-100 dark:border-white/[0.06] max-h-80 overflow-y-auto">
                        <HighlightsPanel
                          annotations={annotations}
                          detachedIds={detachedAnnotationIds}
                          error={annotationsError}
                          onRetry={retryLoadAnnotations}
                          onJump={(ann) => {
                            isolatedFrameRef.current?.jumpToAnnotation(ann.id);
                            setMobileHighlightsOpen(false);
                          }}
                          onEdit={openAnnotationEditor}
                          onDelete={handleDeleteAnnotation}
                        />
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Tab 1: Topic Quiz View */}
              {activeTab === 'quiz' &&
                (hasQuizQuestions && currentNote.quiz ? (
                  <Suspense fallback={<Skeleton className="h-72 w-full" rounded="lg" />}>
                    <QuizSection
                      quiz={currentNote.quiz}
                      noteId={currentNote.note_id}
                      onSwitchToNotes={() => handleTabChange('notes')}
                    />
                  </Suspense>
                ) : (
                  <div className="py-16 text-center space-y-4 border border-[var(--border-subtle)] rounded-2xl bg-[var(--bg-surface)]">
                    <div className="w-12 h-12 rounded-xl bg-purple-500/10 border border-purple-500/20 flex items-center justify-center mx-auto text-purple-600 dark:text-purple-400">
                      <HelpCircle className="w-6 h-6" />
                    </div>
                    <h3 className="text-lg font-bold text-zinc-900 dark:text-zinc-100">
                      Topic Quiz Coming Soon
                    </h3>
                    <p className="text-sm text-zinc-600 dark:text-zinc-400 max-w-md mx-auto">
                      Practice questions for this lecture are currently being reviewed.
                    </p>
                    <button
                      type="button"
                      onClick={() => handleTabChange('notes')}
                      className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors"
                    >
                      Return to Lecture Notes
                    </button>
                  </div>
                ))}

              {/* Tab 2: Notes & Markdown View */}
              {activeTab === 'notes' && (
                <>
                  <ReaderHeader
                    note={currentNote}
                    isHtmlPackage={isHtmlPackage}
                    bookmarked={bookmarked}
                    isStaff={isStaff}
                    linkCopied={linkCopied}
                    density={density}
                    onToggleBookmark={() => toggleBookmark(currentNote.note_id, currentNote.topic_title)}
                    onEditLecture={() => navigate(`/studio/${currentNote.note_id}`)}
                    onCopyLink={handleCopyLink}
                    onChangeDensity={setDensity}
                  />

                  {((currentNote.prerequisites && currentNote.prerequisites.length > 0) ||
                    (currentNote.learning_objectives &&
                      currentNote.learning_objectives.length > 0)) && (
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

                      {currentNote.learning_objectives &&
                        currentNote.learning_objectives.length > 0 && (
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
                      onFrameReady={() => setFrameReadyEpoch((n) => n + 1)}
                      onHighlightsRestored={(_anchoredIds, detachedIds) => {
                        setDetachedAnnotationIds(new Set(detachedIds));
                      }}
                    />
                  ) : (
                    <Suspense fallback={<NoteSkeleton />}>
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
                                <span className="font-semibold text-zinc-700 dark:text-zinc-400 mr-2">
                                  Citations:
                                </span>
                                {section.citations.join('; ')}
                              </div>
                            )}
                          </section>
                        ))}
                      </div>
                    </Suspense>
                  )}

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

                  <LecturePagination
                    notesIndex={notesIndex}
                    currentNote={currentNote}
                    onNavigate={(path) => navigate(path)}
                  />

                  <div id="discussions">
                    <Suspense fallback={<Skeleton className="h-32 w-full" rounded="lg" />}>
                      <CommentSection noteId={currentNote.note_id} />
                    </Suspense>
                  </div>
                </>
              )}
            </article>
          )}
        </div>
      </section>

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
          annotationsError={isHtmlPackage ? annotationsError : undefined}
          onRetryAnnotations={isHtmlPackage ? retryLoadAnnotations : undefined}
          detachedAnnotationIds={detachedAnnotationIds}
          onJumpAnnotation={(ann) => isolatedFrameRef.current?.jumpToAnnotation(ann.id)}
          onEditAnnotation={openAnnotationEditor}
          onDeleteAnnotation={handleDeleteAnnotation}
        />
      )}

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
