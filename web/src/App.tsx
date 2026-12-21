import React, { Suspense, lazy, useState, useEffect, useRef } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { NoteIndexItem } from '@/types/note';
import { fetchNotesIndex, subscribeNotesCacheInvalidation } from '@/services/notesService';
import { Navbar } from '@/components/Navbar';
import { SearchModal } from '@/components/SearchModal';
import { ProfileSetupModal } from '@/components/ProfileSetupModal';
import { NoteRedirector } from '@/components/NoteRedirector';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Layers, AlertCircle, RotateCcw } from 'lucide-react';

const LoginPage = lazy(() => import('@/pages/LoginPage'));
const HomePage = lazy(() => import('@/features/dashboard/HomePage'));
const TermsPage = lazy(() => import('@/pages/TermsPage'));
const PracticePage = lazy(() => import('@/features/practice/PracticePage'));
const LibraryPage = lazy(() => import('@/features/library/LibraryPage'));
const DiscussionsPage = lazy(() => import('@/features/discussions/DiscussionsPage'));
const ReaderPage = lazy(() => import('@/pages/ReaderPage'));
const BookmarksPage = lazy(() => import('@/pages/BookmarksPage'));
const SettingsPage = lazy(() => import('@/pages/SettingsPage'));
const ModerationPage = lazy(() => import('@/pages/ModerationPage'));
const ProfilePage = lazy(() => import('@/pages/ProfilePage'));
const NoteStudioPage = lazy(() => import('@/pages/NoteStudioPage'));

const PageLoadingFallback: React.FC = () => (
  <div className="flex-1 flex flex-col items-center justify-center py-24 space-y-3 select-none">
    <Layers className="w-5 h-5 text-blue-500 animate-spin" />
    <span className="text-xs text-zinc-500 font-mono">Loading view...</span>
  </div>
);

export const App: React.FC = () => {
  const { user, loading: authLoading } = useAuth();
  const location = useLocation();

  const [notesIndex, setNotesIndex] = useState<NoteIndexItem[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [indexLoading, setIndexLoading] = useState(false);
  const [indexError, setIndexError] = useState<string | null>(null);
  const indexRequestIdRef = useRef(0);

  // Global Ctrl+K / Cmd+K search listener (authenticated users only)
  useEffect(() => {
    if (!user) {
      setSearchOpen(false);
      return;
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [user]);

  const loadNotesIndex = () => {
    const reqId = ++indexRequestIdRef.current;
    if (!user) {
      setNotesIndex([]);
      setIndexError(null);
      setIndexLoading(false);
      return;
    }

    setIndexLoading(true);
    setIndexError(null);

    fetchNotesIndex()
      .then((data) => {
        if (indexRequestIdRef.current !== reqId) return;
        setNotesIndex(data);
        setIndexLoading(false);
        setIndexError(null);
      })
      .catch((err) => {
        if (indexRequestIdRef.current !== reqId) return;
        console.warn('Could not fetch notes index:', err);
        setIndexError('Failed to load course catalogue. Please verify your connection.');
        setIndexLoading(false);
      });
  };

  const loadNotesIndexRef = useRef<() => void>(() => {});
  loadNotesIndexRef.current = loadNotesIndex;

  // Fetch approved notes index once authenticated and invalidate in-flight loads on principal changes
  useEffect(() => {
    loadNotesIndex();
    return () => {
      indexRequestIdRef.current += 1;
    };
  }, [user?.user_id, user?.role, user?.max_allowed_term, user?.is_special]);

  // Refresh notes index live when Note Studio invalidates the client notes cache
  useEffect(() => subscribeNotesCacheInvalidation(() => loadNotesIndexRef.current()), []);

  // Loading screen while checking existing auth session
  if (authLoading) {
    return (
      <div className="min-h-screen w-full bg-[var(--bg-canvas)] flex flex-col items-center justify-center space-y-4 select-none">
        <div className="w-10 h-10 rounded-lg bg-[var(--text-primary)] text-[var(--bg-surface)] flex items-center justify-center font-mono font-bold text-sm animate-pulse">
          SST
        </div>
        <div className="flex items-center gap-2 text-xs text-[var(--text-muted)] font-mono">
          <Layers className="w-3.5 h-3.5 animate-spin" />
          <span>Restoring session...</span>
        </div>
      </div>
    );
  }

  const isLoginPage = location.pathname === '/login';
  const isReaderPage = location.pathname.startsWith('/term/') || location.pathname.startsWith('/read/');

  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)] flex flex-col font-sans selection:bg-blue-500/30">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[100] focus:px-3 focus:py-2 focus:rounded-lg focus:bg-blue-600 focus:text-white focus:text-xs focus:font-semibold focus:shadow-lg"
      >
        Skip to main content
      </a>
      {/* Global Navbar (shown everywhere except login wall) */}
      {!isLoginPage && (
        <Navbar
          onOpenSearch={() => setSearchOpen(true)}
          onOpenMobileMenu={() => setIsMobileOpen(true)}
          showMobileMenuButton={isReaderPage}
        />
      )}

      {/* Course Catalogue Loading Error Alert Banner */}
      {indexError && (
        <div
          role="alert"
          className="bg-rose-500/10 border-b border-rose-500/20 px-4 py-2 flex items-center justify-between text-xs text-rose-800 dark:text-rose-200"
        >
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0" />
            <span>{indexError}</span>
          </div>
          <button
            type="button"
            onClick={loadNotesIndex}
            className="flex items-center gap-1.5 px-3 py-1 rounded-md bg-rose-500/20 hover:bg-rose-500/30 text-rose-900 dark:text-rose-100 font-medium transition-colors"
          >
            <RotateCcw className="w-3 h-3" />
            <span>Retry Catalogue</span>
          </button>
        </div>
      )}

      {/* Main Content Router */}
      <main id="main-content" tabIndex={-1} className="flex-1 flex flex-col focus:outline-none">
        <ErrorBoundary>
          <Suspense fallback={<PageLoadingFallback />}>
            <Routes>
          {/* Login Wall */}
          <Route path="/login" element={<LoginPage />} />

          {/* Home Dashboard */}
          <Route
            path="/"
            element={
              user ? (
                <HomePage notes={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Courses / Curriculum Hub */}
          <Route
            path="/courses"
            element={
              user ? (
                <TermsPage notes={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />
          <Route
            path="/terms"
            element={
              user ? (
                <TermsPage notes={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Practice Quizzes */}
          <Route
            path="/practice"
            element={
              user ? (
                <PracticePage notes={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Personal Library */}
          <Route
            path="/library"
            element={
              user ? (
                <LibraryPage notes={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Discussions Directory */}
          <Route
            path="/discussions"
            element={
              user ? (
                <DiscussionsPage notes={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* 3-Island Reader Workspace */}
          <Route
            path="/term/:termId/:subjectCode/:noteId"
            element={
              user ? (
                <ReaderPage
                  notesIndex={notesIndex}
                  indexLoading={indexLoading}
                  isMobileOpen={isMobileOpen}
                  onCloseMobile={() => setIsMobileOpen(false)}
                />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Term redirect helper */}
          <Route
            path="/term/:termId"
            element={
              user ? (
                <ReaderPage
                  notesIndex={notesIndex}
                  indexLoading={indexLoading}
                  isMobileOpen={isMobileOpen}
                  onCloseMobile={() => setIsMobileOpen(false)}
                />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          <Route
            path="/term/:termId/:subjectCode"
            element={
              user ? (
                <ReaderPage
                  notesIndex={notesIndex}
                  indexLoading={indexLoading}
                  isMobileOpen={isMobileOpen}
                  onCloseMobile={() => setIsMobileOpen(false)}
                />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Universal Note Permalink (/read/:noteId) */}
          <Route
            path="/read/:noteId"
            element={
              user ? (
                <NoteRedirector
                  notesIndex={notesIndex}
                  indexLoading={indexLoading}
                />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Bookmarks Page */}
          <Route
            path="/bookmarks"
            element={
              user ? (
                <BookmarksPage notesIndex={notesIndex} />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Default /term route opens student's active term if it has notes, otherwise Curriculum Hub */}
          <Route
            path="/term"
            element={
              user ? (
                <Navigate
                  to={
                    user.active_term && notesIndex.some((n) => n.term.toLowerCase() === `term ${user.active_term}`.toLowerCase())
                      ? `/term/term-${user.active_term}`
                      : '/terms'
                  }
                  replace
                />
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Account Settings Page */}
          <Route
            path="/settings"
            element={
              user ? <SettingsPage /> : <Navigate to="/login" replace state={{ from: location }} />
            }
          />

          {/* Public Student Profile Page */}
          <Route
            path="/profile/:username"
            element={
              user ? <ProfilePage /> : <Navigate to="/login" replace state={{ from: location }} />
            }
          />

          {/* Moderation Queue Page (Admins & Moderators) */}
          <Route
            path="/moderation"
            element={
              user ? (
                user.role === 'admin' || user.role === 'moderator' ? (
                  <ModerationPage />
                ) : (
                  <Navigate to="/terms" replace />
                )
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Note Studio Routes (Admins & Moderators) */}
          <Route
            path="/studio"
            element={
              user ? (
                user.role === 'admin' || user.role === 'moderator' ? (
                  <NoteStudioPage />
                ) : (
                  <Navigate to="/terms" replace />
                )
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />
          <Route
            path="/studio/:noteId"
            element={
              user ? (
                user.role === 'admin' || user.role === 'moderator' ? (
                  <NoteStudioPage />
                ) : (
                  <Navigate to="/terms" replace />
                )
              ) : (
                <Navigate to="/login" replace state={{ from: location }} />
              )
            }
          />

          {/* Fallback route: Authenticated user defaults to Home */}
          <Route
            path="*"
            element={
              <Navigate
                to={user ? "/" : "/login"}
                replace
              />
            }
          />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      </main>

      {/* Global Command Palette Search Overlay */}
      <SearchModal
        isOpen={searchOpen}
        onClose={() => setSearchOpen(false)}
        notes={notesIndex}
      />

      {/* One-time Profile Setup Modal for Special Accounts on First Login */}
      <ProfileSetupModal isOpen={Boolean(user?.needs_profile_setup)} />
    </div>
  );
};
