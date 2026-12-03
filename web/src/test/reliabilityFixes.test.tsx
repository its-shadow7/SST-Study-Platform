import React, { useState } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { api } from '@/services/apiClient';
import { RightSidebar } from '@/components/RightSidebar';
import { Scratchpad } from '@/components/Scratchpad';
import { ReaderPage } from '@/pages/ReaderPage';
import { CommentSection } from '@/components/CommentSection';
import { QuizSection } from '@/components/QuizSection';
import * as notesService from '@/services/notesService';
import * as workspaceService from '@/services/workspaceService';
import { BookmarkProvider } from '@/context/BookmarkContext';

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
}));

const mockStudentUser = {
  user_id: 'student-1',
  email: 'student.25bcs100@sst.scaler.com',
  display_name: 'Student One',
  username: 'student_one',
  status: 'active',
  role: 'student' as const,
  active_term: 5,
  year_of_study: 2,
  max_allowed_term: 8,
};

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: mockStudentUser,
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

function deferred<T>() {
  let resolve!: (val: T) => void;
  let reject!: (err: any) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('Priority 1 Engineering Reliability Fixes (1B - 1E)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    workspaceService.setWorkspaceCacheScope('student-1');
    workspaceService.invalidateScratchpadSummaryCache();
  });

  // 1B: Scratchpad lifecycle and race conditions
  it('uses summary indicator on TOC tab, fetches scratchpad only when opened, and avoids refetches on parent rerender', async () => {
    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/scratchpads/summary') return { note_ids: ['note-a'] };
      if (url === '/api/notes/note-a/scratchpad') {
        return { id: 'sp-a', user_id: 'student-1', note_id: 'note-a', content: 'Server Note A' };
      }
      return {};
    });

    const { rerender } = render(
      <RightSidebar
        noteId="note-a"
        sections={[{ section_id: 's1', heading: 'Intro', body: 'Body', citations: [] }]}
      />
    );

    await waitFor(() =>
      expect(getSpy).toHaveBeenCalledWith('/api/scratchpads/summary')
    );
    // Opening on TOC tab must NOT fetch full scratchpad document
    expect(getSpy).not.toHaveBeenCalledWith('/api/notes/note-a/scratchpad');

    // Open My Notes -> now fetches full scratchpad once
    fireEvent.click(screen.getByRole('button', { name: /My Notes/i }));
    await waitFor(() =>
      expect(getSpy).toHaveBeenCalledWith('/api/notes/note-a/scratchpad')
    );
    expect(await screen.findByDisplayValue('Server Note A')).toBeTruthy();

    // Parent rerender with new sections prop must NOT re-fetch scratchpad
    const callsBeforeRerender = getSpy.mock.calls.filter(
      ([u]) => u === '/api/notes/note-a/scratchpad'
    ).length;
    rerender(
      <RightSidebar
        noteId="note-a"
        sections={[{ section_id: 's1', heading: 'Intro Updated', body: 'Body', citations: [] }]}
      />
    );
    expect(
      getSpy.mock.calls.filter(([u]) => u === '/api/notes/note-a/scratchpad').length
    ).toBe(callsBeforeRerender);
  });

  it('preserves pending scratchpad edits across parent rerenders, flushes on note switch, and flushes on unmount', async () => {
    const noteAGet = deferred<any>();
    const putSpy = vi.spyOn(api, 'put').mockResolvedValue({
      id: 'sp-1',
      user_id: 'student-1',
      note_id: 'note-a',
      content: 'My unsaved edit',
    });
    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/notes/note-a/scratchpad') return noteAGet.promise;
      if (url === '/api/notes/note-b/scratchpad') {
        return { id: 'sp-b', user_id: 'student-1', note_id: 'note-b', content: 'Loaded Note B' };
      }
      return {};
    });

    const Wrapper: React.FC<{ initialNoteId: string }> = ({ initialNoteId }) => {
      const [currId, setCurrId] = useState(initialNoteId);
      const [tick, setTick] = useState(0);
      return (
        <div>
          <button type="button" onClick={() => setTick((t) => t + 1)}>
            Rerender Parent {tick}
          </button>
          <button type="button" onClick={() => setCurrId('note-b')}>
            Switch To B
          </button>
          <Scratchpad noteId={currId} onHasNotesChange={() => {}} />
        </div>
      );
    };

    const { unmount } = render(<Wrapper initialNoteId="note-a" />);
    await waitFor(() => expect(getSpy).toHaveBeenCalledWith('/api/notes/note-a/scratchpad'));

    await act(async () => {
      noteAGet.resolve({ id: 'sp-a', user_id: 'student-1', note_id: 'note-a', content: 'Initial' });
    });
    const textarea = await screen.findByPlaceholderText(/Paste or write notes/i);
    fireEvent.change(textarea, { target: { value: 'First edit' } });

    // Trigger parent rerender during pending debounced save -> must NOT re-fetch or lose edit
    fireEvent.click(screen.getByText(/Rerender Parent/i));
    expect(getSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByDisplayValue('First edit')).toBeTruthy();

    // Switch notes while save is pending -> pending save for note-a must flush immediately
    fireEvent.click(screen.getByText('Switch To B'));
    await waitFor(() =>
      expect(putSpy).toHaveBeenCalledWith('/api/notes/note-a/scratchpad', {
        content: 'First edit',
      })
    );
    expect(await screen.findByDisplayValue('Loaded Note B')).toBeTruthy();

    // Edit note-b and unmount -> pending save for note-b flushes on unmount
    const textareaB = screen.getByPlaceholderText(/Paste or write notes/i);
    fireEvent.change(textareaB, { target: { value: 'Unsaved B edit' } });
    unmount();
    expect(putSpy).toHaveBeenCalledWith('/api/notes/note-b/scratchpad', {
      content: 'Unsaved B edit',
    });
  });

  // 1C: Reader stale-response race
  it('ignores stale ReaderPage note responses when B resolves before A', async () => {
    const deferA = deferred<any>();
    const deferB = deferred<any>();

    vi.spyOn(notesService, 'fetchNoteById').mockImplementation((id: string) => {
      if (id === 'note-a') return deferA.promise;
      if (id === 'note-b') return deferB.promise;
      return Promise.reject(new Error('NOTE_NOT_FOUND'));
    });
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/bookmarks') return { bookmarks: [] };
      if (url === '/api/scratchpads/summary') return { note_ids: [] };
      return { comments: [], total: 0, has_more: false, next_cursor: null };
    });

    const NavButton: React.FC = () => {
      const nav = useNavigate();
      return (
        <button type="button" onClick={() => nav('/term/term-1/cn/note-b')}>
          Switch To Note B
        </button>
      );
    };

    render(
      <MemoryRouter initialEntries={['/term/term-1/cn/note-a']}>
        <BookmarkProvider>
          <NavButton />
          <Routes>
            <Route
              path="/term/:termId/:subjectCode/:noteId"
              element={<ReaderPage notesIndex={[]} isMobileOpen={false} onCloseMobile={() => {}} />}
            />
          </Routes>
        </BookmarkProvider>
      </MemoryRouter>
    );

    // Switch immediately to Note B before Note A finishes
    fireEvent.click(screen.getByText('Switch To Note B'));

    // Resolve B first
    await act(async () => {
      deferB.resolve({
        note_id: 'note-b',
        term: 'Term 1',
        term_number: 1,
        subject_code: 'CN',
        topic_title: 'Lecture B Title',
        summary: 'Summary B',
        tags: [],
        learning_objectives: [],
        sections: [{ section_id: 'sb1', heading: 'Sec B', body: 'Body B', citations: [] }],
        key_takeaways: [],
        last_updated: '2026-01-01',
      });
    });

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Lecture B Title' })
    ).toBeTruthy();

    // Now resolve stale Note A -> must NOT overwrite Lecture B
    await act(async () => {
      deferA.resolve({
        note_id: 'note-a',
        term: 'Term 1',
        term_number: 1,
        subject_code: 'CN',
        topic_title: 'Stale Lecture A Title',
        summary: 'Summary A',
        tags: [],
        learning_objectives: [],
        sections: [{ section_id: 'sa1', heading: 'Sec A', body: 'Body A', citations: [] }],
        key_takeaways: [],
        last_updated: '2026-01-01',
      });
    });

    expect(
      screen.getByRole('heading', { level: 1, name: 'Lecture B Title' })
    ).toBeTruthy();
    expect(screen.queryByText('Stale Lecture A Title')).toBeNull();
  });

  // 1D: Comment root & reply submission failure preserves text and rolls back optimistic UI
  it('retains user text and rolls back optimistic comments when root or reply submission fails, while blocking duplicate submits', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      comments: [
        {
          id: 'root-1',
          note_id: 'note-1',
          user_id: 'other-user',
          content: 'Existing comment',
          parent_id: null,
          score: 1,
          user_vote: null,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          username: 'alice',
        },
      ],
      total: 1,
      has_more: false,
      next_cursor: null,
    });

    const slowPost = deferred<any>();
    let postCallCount = 0;
    vi.spyOn(api, 'post').mockImplementation(async () => {
      postCallCount += 1;
      return slowPost.promise;
    });

    render(<CommentSection noteId="note-1" />);
    expect(await screen.findByText('Existing comment')).toBeTruthy();

    // Root comment fails -> input retained, optimistic item rolled back, duplicate blocked
    const rootTextarea = screen.getByPlaceholderText(/Leave a comment/i) as HTMLTextAreaElement;
    fireEvent.change(rootTextarea, { target: { value: 'Important root question' } });
    const form = rootTextarea.closest('form')!;
    fireEvent.submit(form);
    fireEvent.submit(form); // second rapid submit while in flight
    expect(postCallCount).toBe(1);
    // Both textarea AND optimistic <p> show the text while in flight
    expect(screen.getAllByText('Important root question').length).toBe(2);

    await act(async () => {
      slowPost.reject(Object.assign(new Error('Server down'), { status: 500 }));
    });

    await waitFor(() => {
      expect(screen.getAllByText('Important root question').length).toBe(1);
    });
    expect(rootTextarea.value).toBe('Important root question');

    // Reply fails -> reply text retained and optimistic reply rolled back
    const failReply = deferred<any>();
    vi.spyOn(api, 'post').mockImplementationOnce(async () => failReply.promise);

    fireEvent.click(screen.getByRole('button', { name: 'Reply' }));
    const replyInput = screen.getByPlaceholderText(/Replying to @alice/i) as HTMLTextAreaElement;
    fireEvent.change(replyInput, { target: { value: 'Helpful follow-up reply' } });
    fireEvent.submit(replyInput.closest('form')!);

    expect(screen.getAllByText('Helpful follow-up reply').length).toBe(2);

    await act(async () => {
      failReply.reject(Object.assign(new Error('Rate limit'), { status: 429 }));
    });

    await waitFor(() => {
      expect(screen.getAllByText('Helpful follow-up reply').length).toBe(1);
    });
    expect(replyInput.value).toBe('Helpful follow-up reply');
  });

  // 1E: Quiz state leaking between notes
  it('resets quiz state on noteId change and ignores stale/failed attempt responses from previous note', async () => {
    const attemptA = deferred<any>();
    const attemptB = deferred<any>();

    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/notes/note-q1/quiz/attempt') return attemptA.promise;
      if (url === '/api/notes/note-q2/quiz/attempt') return attemptB.promise;
      return {};
    });

    const quizA = {
      title: 'Quiz A',
      description: 'Desc A',
      estimated_minutes: 5,
      questions: [
        {
          id: 'qa-1',
          type: 'single_choice' as const,
          question: 'Question A1',
          difficulty: 'easy' as const,
          options: [
            { id: 'a1', text: 'Opt A1' },
            { id: 'a2', text: 'Opt A2' },
          ],
          correctOptionIds: ['a1'],
          explanation: 'Exp A1',
        },
      ],
    };

    const quizB = {
      title: 'Quiz B',
      description: 'Desc B',
      estimated_minutes: 5,
      questions: [
        {
          id: 'qb-1',
          type: 'single_choice' as const,
          question: 'Question B1',
          difficulty: 'easy' as const,
          options: [
            { id: 'b1', text: 'Opt B1' },
            { id: 'b2', text: 'Opt B2' },
          ],
          correctOptionIds: ['b1'],
          explanation: 'Exp B1',
        },
      ],
    };

    const { rerender } = render(<QuizSection quiz={quizA} noteId="note-q1" />);

    await act(async () => {
      attemptA.resolve({
        note_id: 'note-q1',
        user_id: 'student-1',
        selected_answers: { 'qa-1': ['a1'] },
        checked_questions: { 'qa-1': true },
        is_completed: true,
        score: 1,
        total_questions: 1,
        percentage: 100,
        question_feedback: {
          'qa-1': { is_correct: true, correct_option_ids: ['a1'], explanation: 'Exp A1' },
        },
      });
    });

    expect(await screen.findByText(/1\/1 Correct/)).toBeTruthy();

    // Switch to Note B while QuizSection remains mounted, and fail B's GET -> state must reset, zero leak from A!
    rerender(<QuizSection quiz={quizB} noteId="note-q2" />);
    expect(screen.queryByText(/1\/1 Correct/)).toBeNull();

    await act(async () => {
      attemptB.reject(new Error('Network error on B'));
    });

    expect(await screen.findByText('Question B1')).toBeTruthy();
    expect(screen.queryByText(/1\/1 Correct/)).toBeNull();
    expect((screen.getByRole('button', { name: 'Check Answer' }) as HTMLButtonElement).disabled).toBe(
      true
    );

    // Also verify stale response from an earlier note request resolving after switch cannot leak
    const lateA = deferred<any>();
    const okC = deferred<any>();
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/notes/note-q3/quiz/attempt') return lateA.promise;
      if (url === '/api/notes/note-q4/quiz/attempt') return okC.promise;
      return {};
    });

    rerender(<QuizSection quiz={quizA} noteId="note-q3" />);
    rerender(<QuizSection quiz={quizB} noteId="note-q4" />);

    await act(async () => {
      okC.resolve({
        note_id: 'note-q4',
        user_id: 'student-1',
        selected_answers: {},
        checked_questions: {},
        is_completed: false,
        score: 0,
        total_questions: 1,
        percentage: 0,
        question_feedback: {},
      });
    });

    await act(async () => {
      lateA.resolve({
        note_id: 'note-q3',
        user_id: 'student-1',
        selected_answers: { 'qa-1': ['a1'] },
        checked_questions: { 'qa-1': true },
        is_completed: true,
        score: 1,
        total_questions: 1,
        percentage: 100,
        question_feedback: {
          'qa-1': { is_correct: true, correct_option_ids: ['a1'], explanation: 'Leaked!' },
        },
      });
    });

    expect(screen.queryByText('Leaked!')).toBeNull();
    expect(screen.queryByText(/1\/1 Correct/)).toBeNull();
  });

  // 2A: Lazy-load comments until visible without duplicate requests or broken note changes
  it('lazy-loads comments on visibility without duplicate calls and resets cleanly on noteId change', async () => {
    let observerCallback: IntersectionObserverCallback | null = null;
    const disconnectSpy = vi.fn();
    const observeSpy = vi.fn();

    class MockIntersectionObserver implements IntersectionObserver {
      readonly root = null;
      readonly rootMargin = '200px 0px';
      readonly thresholds = [0.01];
      constructor(cb: IntersectionObserverCallback) {
        observerCallback = cb;
      }
      observe = observeSpy;
      unobserve = vi.fn();
      disconnect = disconnectSpy;
      takeRecords = () => [];
    }

    const origObserver = (window as any).IntersectionObserver;
    (window as any).IntersectionObserver = MockIntersectionObserver;

    try {
      const getSpy = vi.spyOn(api, 'get').mockResolvedValue({
        comments: [],
        total: 0,
        has_more: false,
        next_cursor: null,
      });

      const { rerender } = render(<CommentSection noteId="lazy-note-1" />);
      expect(observeSpy).toHaveBeenCalledTimes(1);
      expect(getSpy).not.toHaveBeenCalled();

      // Intersect once -> triggers single GET and disconnects observer
      await act(async () => {
        observerCallback?.(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          {} as IntersectionObserver
        );
      });
      await waitFor(() => expect(getSpy).toHaveBeenCalledTimes(1));
      expect(disconnectSpy).toHaveBeenCalled();
      expect(getSpy).toHaveBeenCalledWith(expect.stringContaining('/api/notes/lazy-note-1/comments'));

      // Subsequent visibility callbacks must not trigger duplicate calls
      await act(async () => {
        observerCallback?.(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          {} as IntersectionObserver
        );
      });
      expect(getSpy).toHaveBeenCalledTimes(1);

      // Switching noteId resets activation until new section is observed/intersected
      rerender(<CommentSection noteId="lazy-note-2" />);
      expect(getSpy).toHaveBeenCalledTimes(1);

      await act(async () => {
        observerCallback?.(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          {} as IntersectionObserver
        );
      });
      await waitFor(() => expect(getSpy).toHaveBeenCalledTimes(2));
      expect(getSpy).toHaveBeenLastCalledWith(
        expect.stringContaining('/api/notes/lazy-note-2/comments')
      );
    } finally {
      (window as any).IntersectionObserver = origObserver;
    }
  });

  it('preserves a newly posted comment when an in-flight GET /comments resolves later without it', async () => {
    const slowInitialGet = deferred<any>();
    vi.spyOn(api, 'get').mockImplementationOnce(async () => slowInitialGet.promise);
    vi.spyOn(api, 'post').mockResolvedValueOnce({
      id: 'srv-new-1',
      note_id: 'note-race-comm',
      user_id: 'student-1',
      content: 'Posted before GET finished',
      parent_id: null,
      score: 0,
      user_vote: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      username: 'student_one',
    });

    render(<CommentSection noteId="note-race-comm" />);
    const input = screen.getByPlaceholderText(/Leave a comment/i) as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: 'Posted before GET finished' } });
    await act(async () => {
      fireEvent.submit(input.closest('form')!);
    });

    expect(screen.getByText('Posted before GET finished')).toBeTruthy();

    // Now resolve the pre-POST GET with an empty list -> posted comment must remain visible!
    await act(async () => {
      slowInitialGet.resolve({ comments: [], total: 0, has_more: false, next_cursor: null });
    });

    expect(screen.getByText('Posted before GET finished')).toBeTruthy();
  });

  it('preserves quiz option selection made while initial GET /quiz/attempt is still in flight', async () => {
    const slowAttempt = deferred<any>();
    vi.spyOn(api, 'get').mockImplementationOnce(async () => slowAttempt.promise);

    const quiz = {
      title: 'Race Quiz',
      description: 'Desc',
      estimated_minutes: 5,
      questions: [
        {
          id: 'q1',
          type: 'single_choice' as const,
          question: 'Pick one',
          difficulty: 'easy' as const,
          options: [
            { id: 'o1', text: 'Option One' },
            { id: 'o2', text: 'Option Two' },
          ],
          correctOptionIds: ['o1'],
          explanation: 'Exp',
        },
      ],
    };

    render(<QuizSection quiz={quiz} noteId="note-race-quiz" />);
    fireEvent.click(screen.getByText('Option One'));
    // While initial saved-attempt GET is in flight, Check Answer waits for isLoadingSaved to clear
    expect((screen.getByRole('button', { name: 'Check Answer' }) as HTMLButtonElement).disabled).toBe(
      true
    );

    await act(async () => {
      slowAttempt.resolve({
        note_id: 'note-race-quiz',
        user_id: 'student-1',
        selected_answers: {},
        checked_questions: {},
        is_completed: false,
        score: 0,
        total_questions: 1,
        percentage: 0,
        question_feedback: {},
      });
    });

    // Option One selection survives late empty GET -> Check Answer becomes enabled immediately
    expect((screen.getByRole('button', { name: 'Check Answer' }) as HTMLButtonElement).disabled).toBe(
      false
    );
  });
});
