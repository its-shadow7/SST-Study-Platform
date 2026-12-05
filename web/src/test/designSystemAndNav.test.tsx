import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { Navbar } from '@/components/Navbar';
import { HomePage } from '@/features/dashboard/HomePage';
import { PracticePage } from '@/features/practice/PracticePage';
import { LibraryPage } from '@/features/library/LibraryPage';
import { DiscussionsPage } from '@/features/discussions/DiscussionsPage';
import { appQueryClient, clearPrivateQueryCache, QueryProvider } from '@/app/providers/QueryProvider';
import { ThemeProvider, useTheme } from '@/context/ThemeContext';
import { NoteIndexItem } from '@/types/note';
import { api } from '@/services/apiClient';

let mockRole: 'student' | 'moderator' | 'admin' = 'student';

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      user_id: 'user-test-1',
      email: 'student.25bcs100@sst.scaler.com',
      display_name: 'Test Student',
      username: 'test_student',
      status: 'active',
      role: mockRole,
      active_term: 5,
      year_of_study: 2,
      max_allowed_term: 8,
    },
    loading: false,
    error: null,
    loginWithGoogle: vi.fn(),
    loginDevMock: vi.fn(),
    logout: vi.fn(),
    deleteAccount: vi.fn(),
    refreshSession: vi.fn(),
    updateProfile: vi.fn(),
  }),
}));

vi.mock('@/context/BookmarkContext', () => ({
  useBookmarks: () => ({
    bookmarks: [{ note_id: 'cn-t5-l01', created_at: '2026-12-01T00:00:00Z' }],
    bookmarkedIds: new Set(['cn-t5-l01']),
    isBookmarked: (id: string) => id === 'cn-t5-l01',
    toggleBookmark: vi.fn(),
    loading: false,
  }),
}));

vi.mock('@/components/NotificationsDropdown', () => ({
  NotificationsDropdown: () => <div data-testid="notifications-mock" />,
}));

const sampleNotes: NoteIndexItem[] = [
  {
    note_id: 'cn-t5-l01',
    term: 'Term 5',
    term_number: 5,
    subject_code: 'CN',
    topic_title: 'Introduction to Computer Networks',
    summary: 'Overview of network core, edge, and delay dynamics.',
    learning_objectives: ['Understand packet switching'],
    tags: ['Networking'],
    last_updated: '2026-12-01T00:00:00Z',
    approval_status: 'approved',
  },
  {
    note_id: 'cml-t5-l01',
    term: 'Term 5',
    term_number: 5,
    subject_code: 'CML',
    topic_title: 'Introduction to Classical Machine Learning',
    summary: 'Supervised and unsupervised learning fundamentals.',
    learning_objectives: ['Distinguish regression and classification'],
    tags: ['ML'],
    last_updated: '2026-12-01T00:00:00Z',
    approval_status: 'approved',
  },
];

describe('Phase 3 Design System, TanStack Query & App Shell', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockRole = 'student';
    localStorage.clear();
    document.documentElement.className = '';
    appQueryClient.clear();
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url.startsWith('/api/annotation-collections')) return { collections: [] };
      if (url.startsWith('/api/annotations')) return { items: [], total: 0, limit: 20, offset: 0, has_more: false };
      return {};
    });
  });

  it('renders main navigation links for students and hides staff links', () => {
    render(
      <MemoryRouter>
        <ThemeProvider>
          <Navbar onOpenSearch={vi.fn()} />
        </ThemeProvider>
      </MemoryRouter>
    );

    expect(screen.getByRole('link', { name: /^Home$/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /^Courses$/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /^Practice$/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /^Library$/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /^Discussions$/i })).toBeTruthy();

    expect(screen.queryByRole('link', { name: /Note Studio/i })).toBeNull();
    expect(screen.queryByRole('link', { name: /Moderation/i })).toBeNull();
  });

  it('shows Note Studio and Moderation links for moderator/admin', () => {
    mockRole = 'moderator';
    render(
      <MemoryRouter>
        <ThemeProvider>
          <Navbar onOpenSearch={vi.fn()} />
        </ThemeProvider>
      </MemoryRouter>
    );

    expect(screen.getByRole('link', { name: /Note Studio/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Moderation/i })).toBeTruthy();
  });

  it('renders Home, Practice, Library, and Discussions with real data and zero AI placeholders', () => {
    const { container } = render(
      <MemoryRouter>
        <QueryProvider>
          <HomePage notes={sampleNotes} />
          <PracticePage notes={sampleNotes} />
          <LibraryPage notes={sampleNotes} />
          <DiscussionsPage notes={sampleNotes} />
        </QueryProvider>
      </MemoryRouter>
    );

    expect(screen.getByText(/Welcome back, Test/i)).toBeTruthy();
    expect(screen.getByText(/Practice Quizzes/i)).toBeTruthy();
    expect(screen.getByText(/Personal Library/i)).toBeTruthy();
    expect(screen.getByText(/Course Discussions/i)).toBeTruthy();
    expect(screen.getAllByText('Introduction to Computer Networks').length).toBeGreaterThanOrEqual(1);
    expect(container.textContent).not.toMatch(/Ask AI|AI Assistant|AI Summary|Flashcards/i);
  });

  it('clears private TanStack Query cache via clearPrivateQueryCache', () => {
    appQueryClient.setQueryData(['user-test-1', 'annotations'], [{ id: 'a1' }]);
    expect(appQueryClient.getQueryData(['user-test-1', 'annotations'])).toEqual([{ id: 'a1' }]);

    clearPrivateQueryCache();
    expect(appQueryClient.getQueryData(['user-test-1', 'annotations'])).toBeUndefined();
  });

  it('toggles light and dark classes on documentElement cleanly', () => {
    const ThemeHarness: React.FC = () => {
      const { resolvedTheme, toggleTheme } = useTheme();
      return (
        <button type="button" onClick={toggleTheme}>
          Theme: {resolvedTheme}
        </button>
      );
    };

    render(
      <ThemeProvider>
        <ThemeHarness />
      </ThemeProvider>
    );

    expect(document.documentElement.classList.contains('dark')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /Theme:/i }));
    expect(document.documentElement.classList.contains('light')).toBe(true);
    expect(document.documentElement.classList.contains('dark')).toBe(false);
  });
});
