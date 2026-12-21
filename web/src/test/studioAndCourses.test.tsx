import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { StudioVersionManager } from '@/components/studio/StudioVersionManager';
import { NoteStudioPage } from '@/pages/NoteStudioPage';
import { TermsPage } from '@/pages/TermsPage';
import * as notesService from '@/services/notesService';
import { api } from '@/services/apiClient';
import { Note, NoteIndexItem } from '@/types/note';

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      user_id: 'staff-1',
      email: 'staff@sst.scaler.com',
      display_name: 'Staff Admin',
      username: 'staff',
      status: 'active',
      role: 'admin',
      active_term: 5,
      year_of_study: 2,
      max_allowed_term: 16,
    },
    loading: false,
    error: null,
  }),
}));

vi.mock('@/services/curriculumService', () => ({
  useCurriculumConfig: () => ({
    total_terms: 16,
    terms_per_year: 4,
    academic_start_month: 7,
    allowed_domain: 'sst.scaler.com',
  }),
}));

const htmlNote: Note = {
  schema_version: 2,
  note_id: 'cn-t5-l06',
  term: 'Term 5',
  term_number: 5,
  subject_code: 'CN',
  topic_title: 'Shortest Path Routing',
  tags: ['Dijkstra'],
  learning_objectives: [],
  summary: 'Routing',
  key_takeaways: [],
  sections: [],
  last_updated: '2026-12-03T00:00:00Z',
  approval_status: 'approved',
  content_format: 'html_package',
  html_package: {
    current_version: 2,
    storage_prefix: 'lectures/cn-t5-l06/versions/2',
    entry_file: 'index.html',
    content_checksum: 'checksum-v2-abcdef123456',
    bridge_protocol_version: 1,
    versions: [
      {
        version: 1,
        checksum: 'checksum-v1-111111',
        storage_prefix: 'lectures/cn-t5-l06/versions/1',
        entry_file: 'index.html',
        bridge_protocol_version: 1,
        status: 'published',
        created_at: '2026-12-01T00:00:00Z',
        created_by: 'admin',
      },
      {
        version: 2,
        checksum: 'checksum-v2-222222',
        storage_prefix: 'lectures/cn-t5-l06/versions/2',
        entry_file: 'index.html',
        bridge_protocol_version: 1,
        status: 'published',
        created_at: '2026-12-03T00:00:00Z',
        created_by: 'admin',
      },
    ],
  },
};

const sampleIndex: NoteIndexItem[] = [
  {
    note_id: 'cn-t5-l06',
    term: 'Term 5',
    term_number: 5,
    subject_code: 'CN',
    topic_title: 'Shortest Path Routing',
    summary: 'Routing',
    learning_objectives: [],
    tags: [],
    last_updated: '2026-12-03T00:00:00Z',
    approval_status: 'approved',
    content_format: 'html_package',
  },
];

describe('Phase 9 StudioVersionManager & Courses (TermsPage)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('displays immutable HTML versions and triggers rollback to non-active version', async () => {
    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ current_version: 1 });
    const onRolledBack = vi.fn();

    render(<StudioVersionManager note={htmlNote} onRolledBack={onRolledBack} />);

    expect(screen.getByText('html_package')).toBeTruthy();
    expect(screen.getAllByText('v2').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('v1')).toBeTruthy();

    const rollbackButtons = screen.getAllByRole('button', { name: /Rollback/i });
    // v2 is active (disabled), v1 is enabled
    expect((rollbackButtons[0] as HTMLButtonElement).disabled).toBe(true);
    expect((rollbackButtons[1] as HTMLButtonElement).disabled).toBe(false);

    fireEvent.click(rollbackButtons[1]);
    fireEvent.click(screen.getByRole('button', { name: /Confirm v1/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/api/notes/cn-t5-l06/versions/1/rollback')
    );
    expect(onRolledBack).toHaveBeenCalled();
  });

  it('groups TermsPage by academic year, highlights current term, and filters by search', () => {
    render(
      <MemoryRouter>
        <TermsPage notes={sampleIndex} />
      </MemoryRouter>
    );

    expect(screen.getByText('Academic Year 1')).toBeTruthy();
    expect(screen.getByText('Academic Year 2')).toBeTruthy();
    expect(screen.getByText('Current Term')).toBeTruthy();
    expect(screen.getByText('Interactive HTML')).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText(/Search terms, subjects, or lectures/i), {
      target: { value: 'Shortest Path' },
    });
    expect(screen.getByText('Term 5')).toBeTruthy();
    expect(screen.queryByText('Term 1')).toBeNull();
  });

  it('preserves HTML package version manager on Note Studio save and isolates failed route loads', async () => {
    const noteA: Note = {
      ...htmlNote,
      note_id: 'cn-t5-l06',
      topic_title: 'Note A Title',
    };
    const fetchSpy = vi
      .spyOn(notesService, 'fetchNoteById')
      .mockResolvedValueOnce(noteA)
      .mockRejectedValueOnce(new Error('404 Note B not found'))
      .mockResolvedValueOnce({ ...noteA, note_id: 'note-b', topic_title: 'Note B Recovered' });
    const saveSpy = vi.spyOn(notesService, 'saveNote').mockImplementation(async (n) => n as Note);

    const NavHelper = () => {
      const navigate = useNavigate();
      return (
        <button type="button" onClick={() => navigate('/studio/note-b')}>
          Go To Note B
        </button>
      );
    };

    render(
      <MemoryRouter initialEntries={['/studio/cn-t5-l06']}>
        <NavHelper />
        <Routes>
          <Route path="/studio/:noteId" element={<NoteStudioPage />} />
        </Routes>
      </MemoryRouter>
    );

    // Note A loads with HTML version manager
    await waitFor(() => expect(screen.getByDisplayValue('Note A Title')).toBeTruthy());
    expect(screen.getByText('html_package')).toBeTruthy();

    // Save Note A -> HTML version manager stays visible
    fireEvent.click(screen.getByRole('button', { name: /Publish/i }));
    await waitFor(() => expect(saveSpy).toHaveBeenCalled());
    expect(screen.getByText('html_package')).toBeTruthy();

    // Navigate to Note B which fails -> Note A content must not be visible, Retry works
    fireEvent.click(screen.getByRole('button', { name: /Go To Note B/i }));
    await waitFor(() => expect(screen.getByText('Unable to Load Lecture')).toBeTruthy());
    expect(screen.queryByDisplayValue('Note A Title')).toBeNull();

    // Retry loads Note B
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => expect(screen.getByDisplayValue('Note B Recovered')).toBeTruthy());
    expect(fetchSpy).toHaveBeenCalledTimes(3);
  });
});
