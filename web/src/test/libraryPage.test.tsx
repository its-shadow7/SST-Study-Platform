import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { LibraryPage } from '@/features/library/LibraryPage';
import { QueryProvider, appQueryClient } from '@/app/providers/QueryProvider';
import { api } from '@/services/apiClient';
import { NoteIndexItem } from '@/types/note';

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      user_id: 'lib-user-1',
      email: 'lib.25bcs100@sst.scaler.com',
      display_name: 'Lib Student',
      username: 'lib_student',
      status: 'active',
      role: 'student',
      active_term: 5,
      year_of_study: 2,
      max_allowed_term: 8,
    },
    loading: false,
    error: null,
  }),
}));

vi.mock('@/context/BookmarkContext', () => ({
  useBookmarks: () => ({
    bookmarks: [{ note_id: 'cn-t5-l06', created_at: '2026-12-03T00:00:00Z' }],
    bookmarkedIds: new Set(['cn-t5-l06']),
    isBookmarked: (id: string) => id === 'cn-t5-l06',
    toggleBookmark: vi.fn(),
    loading: false,
  }),
}));

const notesIndex: NoteIndexItem[] = [
  {
    note_id: 'cn-t5-l06',
    term: 'Term 5',
    term_number: 5,
    subject_code: 'CN',
    topic_title: 'Shortest Path Routing',
    summary: 'Routing',
    learning_objectives: [],
    tags: ['Dijkstra'],
    last_updated: '2026-12-03T00:00:00Z',
    approval_status: 'approved',
  },
];

describe('Phase 8 Global Library', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    appQueryClient.clear();
  });

  it('renders highlights with detached badge, jump link, search/color filters, pagination, and collections', async () => {
    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url.startsWith('/api/annotation-collections')) {
        return {
          collections: [
            { id: 'col-1', user_id: 'lib-user-1', name: 'Midterm Prep', description: 'CN', created_at: '2026-12-03T00:00:00Z' },
          ],
        };
      }
      if (url.startsWith('/api/annotations')) {
        return {
          items: [
            {
              id: 'ann-1',
              user_id: 'lib-user-1',
              lecture_id: 'cn-t5-l06',
              source_type: 'html_package',
              section_id: 'sec-l06-01',
              block_id: 'blk-l06-01-greedy',
              selected_text: 'greedy invariant holds true',
              prefix: '',
              suffix: '',
              start_offset: 0,
              end_offset: 27,
              content_version: 1,
              color: 'yellow',
              note: 'Core proof',
              tags: ['exam'],
              collection_id: 'col-1',
              status: 'detached',
              created_at: '2026-12-03T00:00:00Z',
              updated_at: '2026-12-03T00:00:00Z',
            },
          ],
          total: 25,
          limit: 20,
          offset: 0,
          has_more: true,
        };
      }
      return {};
    });

    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({
      id: 'col-2',
      user_id: 'lib-user-1',
      name: 'CN Revision',
      description: '',
      created_at: '2026-12-03T00:00:00Z',
    });

    render(
      <MemoryRouter>
        <QueryProvider>
          <LibraryPage notes={notesIndex} />
        </QueryProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText(/greedy invariant holds true/i)).toBeTruthy();
    expect(screen.getByText('Detached', { selector: 'span' })).toBeTruthy();

    const jumpLink = screen.getByRole('link', { name: /Jump to passage/i });
    expect(jumpLink.getAttribute('href')).toBe('/term/term-5/cn/cn-t5-l06?annotationId=ann-1');

    // Pagination Next increments offset=20
    fireEvent.click(screen.getByRole('button', { name: /^Next$/i }));
    await waitFor(() =>
      expect(getSpy.mock.calls.some(([u]) => u.includes('offset=20'))).toBe(true)
    );

    // Color filter triggers filtered query
    fireEvent.change(screen.getByLabelText('Filter by color'), { target: { value: 'blue' } });
    await waitFor(() =>
      expect(getSpy.mock.calls.some(([u]) => u.includes('color=blue'))).toBe(true)
    );

    // Collections tab creates a new collection
    fireEvent.click(screen.getByRole('button', { name: /Collections/i }));
    fireEvent.change(screen.getByPlaceholderText(/Collection name/i), {
      target: { value: 'CN Revision' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Create$/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/api/annotation-collections', {
        name: 'CN Revision',
        description: '',
      })
    );
  });
});
