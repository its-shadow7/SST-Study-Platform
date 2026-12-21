import React, { useEffect, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { useTheme } from '@/context/ThemeContext';
import { NotificationsDropdown } from './NotificationsDropdown';
import { RoleBadge } from './RoleBadge';
import { isSafeHttpsUrl } from '@/shared/lib/url';
import {
  Search,
  Home,
  BookOpen,
  CheckSquare,
  Library,
  MessageSquare,
  LogIn,
  LogOut,
  Menu,
  PanelLeft,
  X,
  ShieldAlert,
  FileText,
  HelpCircle,
  Sun,
  Moon,
  FileEdit,
} from 'lucide-react';

interface NavbarProps {
  onOpenSearch: () => void;
  onOpenMobileMenu?: () => void;
  showMobileMenuButton?: boolean;
}

export const Navbar: React.FC<NavbarProps> = ({
  onOpenSearch,
  onOpenMobileMenu,
  showMobileMenuButton = false,
}) => {
  const { user, logout } = useAuth();
  const { resolvedTheme, toggleTheme } = useTheme();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const isCurrent = (path: string) =>
    path === '/' ? location.pathname === '/' : location.pathname.startsWith(path);
  const pathParts = location.pathname.split('/').filter(Boolean);
  const isReaderPage = (pathParts[0] === 'term' && pathParts.length >= 4) || pathParts[0] === 'read';
  const activeTab = searchParams.get('tab') === 'quiz' ? 'quiz' : 'notes';

  // Close mobile global nav drawer on route change
  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname, location.search]);

  // Dismiss mobile global nav drawer on Escape
  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMobileNavOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [mobileNavOpen]);

  const handleSwitchTab = (tab: 'notes' | 'quiz') => {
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

  const isStaff = user?.role === 'admin' || user?.role === 'moderator';

  const mainNavItems = [
    { to: '/', label: 'Home', icon: Home, active: isCurrent('/') },
    {
      to: '/courses',
      label: 'Courses',
      icon: BookOpen,
      active: isCurrent('/courses') || isCurrent('/terms') || isCurrent('/term'),
    },
    { to: '/practice', label: 'Practice', icon: CheckSquare, active: isCurrent('/practice') },
    {
      to: '/library',
      label: 'Library',
      icon: Library,
      active: isCurrent('/library') || isCurrent('/bookmarks'),
    },
    { to: '/discussions', label: 'Discussions', icon: MessageSquare, active: isCurrent('/discussions') },
  ];

  return (
    <>
      <header className="sticky top-0 z-40 h-14 w-full border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/90 backdrop-blur-md px-4 sm:px-6 flex items-center justify-between select-none transition-colors">
        {/* Left: Mobile Toggles & Brand Logo */}
        <div className="flex items-center gap-1.5 sm:gap-2.5">
          {user && (
            <button
              type="button"
              onClick={() => setMobileNavOpen((prev) => !prev)}
              className="p-1.5 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] md:hidden transition-colors"
              title="Toggle global navigation"
              aria-label="Toggle global navigation"
              aria-expanded={mobileNavOpen}
            >
              {mobileNavOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          )}

          {showMobileMenuButton && (
            <button
              type="button"
              onClick={onOpenMobileMenu}
              className="p-1.5 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] lg:hidden transition-colors"
              title="Open lecture navigation"
              aria-label="Open course navigation menu"
            >
              <PanelLeft className="w-5 h-5" />
            </button>
          )}

          <Link to={user ? '/' : '/login'} className="flex items-center gap-2.5 group">
            <div className="w-7 h-7 rounded-md bg-[var(--text-primary)] text-[var(--bg-surface)] flex items-center justify-center font-mono font-bold text-[11px] tracking-tight">
              SST
            </div>
            <div className="hidden sm:flex flex-col leading-none">
              <span className="text-[13px] font-semibold tracking-tight text-[var(--text-primary)]">
                SST Study
              </span>
              <span className="text-[10px] text-[var(--text-muted)] font-mono mt-0.5">
                Scaler School of Tech
              </span>
            </div>
          </Link>
        </div>

        {/* Center: Global Navigation, Reader Mode Toggle & Search Trigger */}
        <div className="flex items-center gap-2 sm:gap-3">
          {isReaderPage && (
            <div className="flex items-center p-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]">
              <button
                type="button"
                aria-pressed={activeTab === 'notes'}
                onClick={() => handleSwitchTab('notes')}
                title="View Lecture Notes"
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs transition-colors ${
                  activeTab === 'notes'
                    ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] font-medium shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <FileText className="w-3.5 h-3.5" />
                <span>Notes</span>
              </button>
              <button
                type="button"
                aria-pressed={activeTab === 'quiz'}
                onClick={() => handleSwitchTab('quiz')}
                title="Practice Lecture Quiz"
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs transition-colors ${
                  activeTab === 'quiz'
                    ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] font-medium shadow-sm'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <HelpCircle className="w-3.5 h-3.5" />
                <span>Topic Quiz</span>
              </button>
            </div>
          )}

          {user && (
            <nav className="hidden md:flex items-center gap-0.5 text-xs" aria-label="Main navigation">
              {mainNavItems.map(({ to, label, icon: Icon, active }) => (
                <Link
                  key={to}
                  to={to}
                  aria-current={active ? 'page' : undefined}
                  className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md transition-colors ${
                    active
                      ? 'bg-[var(--bg-subtle)] text-[var(--text-primary)] font-medium'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]/60'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{label}</span>
                </Link>
              ))}

              {isStaff && (
                <>
                  <span className="mx-1 h-4 w-px bg-[var(--border-subtle)]" aria-hidden="true" />
                  <Link
                    to="/studio"
                    aria-current={isCurrent('/studio') ? 'page' : undefined}
                    className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md transition-colors ${
                      isCurrent('/studio')
                        ? 'bg-[var(--accent-subtle)] text-[var(--accent-primary)] font-medium'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]/60'
                    }`}
                  >
                    <FileEdit className="w-3.5 h-3.5" />
                    <span>Note Studio</span>
                  </Link>
                  <Link
                    to="/moderation"
                    aria-current={isCurrent('/moderation') ? 'page' : undefined}
                    className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md transition-colors ${
                      isCurrent('/moderation')
                        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300 font-medium'
                        : 'text-amber-700 dark:text-amber-400 hover:bg-amber-500/10'
                    }`}
                  >
                    <ShieldAlert className="w-3.5 h-3.5" />
                    <span>Moderation</span>
                  </Link>
                </>
              )}
            </nav>
          )}

          {/* Command Palette Trigger */}
          <button
            type="button"
            onClick={onOpenSearch}
            aria-label="Search lecture notes"
            className={`flex items-center gap-2 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/70 hover:bg-[var(--bg-subtle)] hover:border-[var(--border-strong)] text-xs text-[var(--text-muted)] transition-colors ${
              isReaderPage ? 'px-2 sm:px-2.5 sm:w-52' : 'px-2.5 w-36 sm:w-52'
            }`}
          >
            <Search className="w-3.5 h-3.5 shrink-0" />
            <span className={`${isReaderPage ? 'hidden sm:inline' : ''} flex-1 text-left truncate`}>
              Search...
            </span>
            <kbd className="hidden lg:inline-flex items-center px-1.5 py-0.5 text-[10px] font-mono rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
              Ctrl K
            </kbd>
          </button>
        </div>

        {/* Right: Theme Toggle / Notifications / Settings / Sign Out */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} mode`}
            title={`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} mode`}
            className="p-1.5 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)] border border-[var(--border-subtle)] transition-colors flex items-center justify-center"
          >
            {resolvedTheme === 'dark' ? (
              <Sun className="w-4 h-4 text-amber-400" />
            ) : (
              <Moon className="w-4 h-4 text-[var(--accent-primary)]" />
            )}
          </button>

          {user ? (
            <div className="flex items-center gap-1.5">
              <NotificationsDropdown />

              <Link
                to="/settings"
                aria-label="Profile settings"
                aria-current={isCurrent('/settings') ? 'page' : undefined}
                className={`flex items-center gap-2 px-2 py-1 rounded-md transition-colors border ${
                  isCurrent('/settings')
                    ? 'bg-[var(--bg-subtle)] border-[var(--border-strong)] text-[var(--text-primary)]'
                    : 'border-transparent hover:border-[var(--border-subtle)] hover:bg-[var(--bg-subtle)]/60 text-[var(--text-secondary)]'
                }`}
                title="Profile & Settings"
              >
                <div className="w-6 h-6 rounded-full overflow-hidden bg-[var(--accent-primary)] flex items-center justify-center text-[10px] font-semibold text-white shrink-0">
                  {isSafeHttpsUrl(user.avatar_url) ? (
                    <img
                      src={user.avatar_url}
                      alt={user.display_name}
                      className="w-full h-full object-cover"
                      onError={(e) => {
                        (e.currentTarget as HTMLElement).style.display = 'none';
                      }}
                    />
                  ) : (
                    <span>{(user.display_name || user.email).charAt(0).toUpperCase()}</span>
                  )}
                </div>

                <div className="hidden xl:flex flex-col text-left leading-tight">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs font-medium text-[var(--text-primary)] truncate max-w-[100px]">
                      {user.display_name}
                    </span>
                    <RoleBadge role={user.role} size="sm" />
                  </div>
                  <span className="text-[10px] text-[var(--text-muted)] font-mono truncate max-w-[110px]">
                    @{user.username || 'student'} · T{user.active_term || 1}
                  </span>
                </div>
              </Link>

              <button
                type="button"
                onClick={() => logout()}
                title="Sign Out"
                aria-label="Sign out of account"
                className="p-1.5 rounded-md text-[var(--text-muted)] hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          ) : (
            <Link
              to="/login"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium transition-colors"
            >
              <LogIn className="w-3.5 h-3.5" />
              <span>Sign In</span>
            </Link>
          )}
        </div>
      </header>

      {/* Mobile Navigation Drawer */}
      {user && mobileNavOpen && (
        <nav
          aria-label="Mobile global navigation"
          className="md:hidden border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 space-y-1"
        >
          {mainNavItems.map(({ to, label, icon: Icon, active }) => (
            <Link
              key={to}
              to={to}
              aria-current={active ? 'page' : undefined}
              onClick={() => setMobileNavOpen(false)}
              className={`flex items-center gap-2.5 px-3 py-2 rounded-md text-xs ${
                active
                  ? 'bg-[var(--bg-subtle)] text-[var(--text-primary)] font-medium'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]/60'
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{label}</span>
            </Link>
          ))}
          {isStaff && (
            <>
              <Link
                to="/studio"
                aria-current={isCurrent('/studio') ? 'page' : undefined}
                onClick={() => setMobileNavOpen(false)}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-md text-xs ${
                  isCurrent('/studio')
                    ? 'bg-[var(--accent-subtle)] text-[var(--accent-primary)] font-medium'
                    : 'text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]/60'
                }`}
              >
                <FileEdit className="w-4 h-4" />
                <span>Note Studio</span>
              </Link>
              <Link
                to="/moderation"
                aria-current={isCurrent('/moderation') ? 'page' : undefined}
                onClick={() => setMobileNavOpen(false)}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-md text-xs ${
                  isCurrent('/moderation')
                    ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300 font-medium'
                    : 'text-amber-700 dark:text-amber-400 hover:bg-amber-500/10'
                }`}
              >
                <ShieldAlert className="w-4 h-4" />
                <span>Moderation</span>
              </Link>
            </>
          )}
        </nav>
      )}
    </>
  );
};
