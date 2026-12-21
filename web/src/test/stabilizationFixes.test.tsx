import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act, renderHook } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { BRIDGE_PROTOCOL_VERSION, restoreHighlightsInRoot } from '@sst/lecture-bridge';
import { IsolatedLectureFrame } from '@/features/lecture-bridge/IsolatedLectureFrame';
import { QuizSection } from '@/components/QuizSection';
import { MarkdownViewer } from '@/components/MarkdownViewer';
import { CommentThread } from '@/components/comments/CommentThread';
import { ModerationPage } from '@/pages/ModerationPage';
import { ProfilePage } from '@/pages/ProfilePage';
import { NotificationsDropdown } from '@/components/NotificationsDropdown';
import { StudioDeleteModal } from '@/components/studio/StudioDeleteModal';
import { QuizResetModal } from '@/components/quiz/QuizResetModal';
import { TermsPage } from '@/pages/TermsPage';
import { ReportModal } from '@/components/ReportModal';
import { NoteRedirector } from '@/components/NoteRedirector';
import { useReaderAnnotations } from '@/pages/useReaderAnnotations';
import { api, refreshAuthSession, ApiError } from '@/services/apiClient';
import { appQueryClient } from '@/app/providers/QueryProvider';
import type { Note } from '@/types/note';

let mockUser: any = {
  user_id: 'u-1',
  email: 'student.26bcs001@sst.scaler.com',
  display_name: 'Test Student',
  username: 'student1',
  role: 'student',
  active_term: 1,
  year_of_study: 1,
  max_allowed_term: 4,
  is_special: false,
};

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock('@/context/ThemeContext', () => ({
  useTheme: () => ({
    theme: 'dark',
    resolvedTheme: 'dark',
    setTheme: vi.fn(),
    toggleTheme: vi.fn(),
  }),
}));

vi.mock('@/services/curriculumService', () => ({
  useCurriculumConfig: () => ({
    total_terms: 16,
    terms_per_year: 4,
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
}));

describe('Stabilization Regression Suite', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    mockUser = {
      user_id: 'u-1',
      email: 'student.26bcs001@sst.scaler.com',
      display_name: 'Test Student',
      username: 'student1',
      role: 'student',
      active_term: 1,
      year_of_study: 1,
      max_allowed_term: 4,
      is_special: false,
    };
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('IsolatedLectureFrame rejects non-null origins, duplicate ready, and post-handshake window messages, and invokes onFrameReady on reload', async () => {
    const postSpy = vi
      .spyOn(api, 'post')
      .mockResolvedValue({
        note_id: 'cn-t5-l06',
        version: 1,
        entry_url: 'http://127.0.0.1:8001/c/tok1/lectures/cn-t5-l06/versions/1/index.html',
        expires_at: new Date(Date.now() - 1000).toISOString(),
        bridge_protocol_version: 1,
        content_checksum: 'abc',
      });
    const onOutlineChange = vi.fn();
    const onFrameReady = vi.fn();

    render(
      <IsolatedLectureFrame
        noteId="cn-t5-l06"
        title="Security Frame"
        onOutlineChange={onOutlineChange}
        onFrameReady={onFrameReady}
      />
    );

    const iframe = await screen.findByTitle('Security Frame');
    let initCalls = 0;
    const fakeWin = {
      postMessage: vi.fn(() => {
        initCalls += 1;
      }),
    } as unknown as Window;
    Object.defineProperty(iframe, 'contentWindow', { value: fakeWin, configurable: true });

    // Pre-handshake non-ready window.message payloads (toc/selection) must be ignored
    for (const preMsg of [
      {
        type: 'sst:bridge:toc',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        sections: [{ sectionId: 'pre-spoof', title: 'Pre Spoofed', level: 2 }],
      },
      {
        type: 'sst:bridge:selection',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        anchor: { sectionId: 's', blockId: 'b', selectedText: 'x', prefix: '', suffix: '', startOffset: 0, endOffset: 1 },
        rect: { top: 0, left: 0, width: 1, height: 1 },
      },
    ]) {
      window.dispatchEvent(new MessageEvent('message', { origin: 'null', source: fakeWin, data: preMsg }));
    }
    expect(onOutlineChange).not.toHaveBeenCalled();

    // Non-'null' origins must be ignored
    for (const badOrigin of ['https://evil.example', '']) {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: badOrigin,
          source: fakeWin,
          data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
        })
      );
    }
    expect(initCalls).toBe(0);
    expect(onFrameReady).not.toHaveBeenCalled();

    // Capture transferred MessagePort for stale-port test after reload
    let firstPort: MessagePort | null = null;
    (fakeWin as any).postMessage = vi.fn((_msg: any, _target: any, transfer?: Transferable[]) => {
      initCalls += 1;
      if (transfer && transfer[0]) {
        firstPort = transfer[0] as MessagePort;
      }
    });

    // Valid opaque 'null' origin completes handshake once
    window.dispatchEvent(
      new MessageEvent('message', {
        origin: 'null',
        source: fakeWin,
        data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
      })
    );
    expect(initCalls).toBe(1);
    expect(onFrameReady).toHaveBeenCalledTimes(1);

    // Malformed payload on MessagePort must be ignored safely
    firstPort!.postMessage({ type: 'sst:bridge:toc', protocolVersion: 999, sections: 'bad' });
    expect(onOutlineChange).not.toHaveBeenCalled();

    // Duplicate sst:bridge:ready is ignored
    window.dispatchEvent(
      new MessageEvent('message', {
        origin: 'null',
        source: fakeWin,
        data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
      })
    );
    expect(initCalls).toBe(1);

    // Post-handshake window.message spoofing is ignored (must arrive on MessagePort)
    window.dispatchEvent(
      new MessageEvent('message', {
        origin: 'null',
        source: fakeWin,
        data: {
          type: 'sst:bridge:toc',
          protocolVersion: BRIDGE_PROTOCOL_VERSION,
          sections: [{ sectionId: 'spoof', title: 'Spoofed', level: 2 }],
        },
      })
    );
    expect(onOutlineChange).not.toHaveBeenCalled();

    // Reloading session resets handshakeCompletedRef, discards old port, and fires onFrameReady again
    await act(async () => {
      fireEvent(document, new Event('visibilitychange'));
    });
    const reloadBtn = await screen.findByRole('button', { name: /Reload Session/i });
    postSpy.mockResolvedValueOnce({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'http://127.0.0.1:8001/c/tok2/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      bridge_protocol_version: 1,
      content_checksum: 'abc',
    });
    fireEvent.click(reloadBtn);

    const iframe2 = await screen.findByTitle('Security Frame');
    Object.defineProperty(iframe2, 'contentWindow', { value: fakeWin, configurable: true });
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
        })
      );
    });
    expect(onFrameReady).toHaveBeenCalledTimes(2);

    // Late message arriving on the superseded first session port must be ignored
    firstPort!.postMessage({
      type: 'sst:bridge:toc',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      sections: [{ sectionId: 'stale-port', title: 'Stale Port', level: 2 }],
    });
    expect(onOutlineChange).not.toHaveBeenCalled();
  });

  it('restoreHighlightsInRoot matches multi-occurrence highlights across whitespace indentation changes', () => {
    const root = document.createElement('div');
    root.innerHTML =
      '<div data-sst-block-id="b1"><p>alpha   \n  target   one and beta target two</p></div>';
    const res = restoreHighlightsInRoot(root, [
      {
        annotationId: 'ann-ws',
        sectionId: 's1',
        blockId: 'b1',
        selectedText: 'target',
        prefix: 'alpha ',
        suffix: ' one',
        startOffset: 999,
        endOffset: 1005,
        color: 'yellow',
      },
    ]);
    expect(res.anchoredIds).toEqual(['ann-ws']);
    expect(res.detachedIds).toEqual([]);
  });

  it('QuizSection handles empty questions array without crashing', () => {
    render(
      <QuizSection
        quiz={{ title: 'Empty Quiz', description: '', estimated_minutes: 0, questions: [] }}
        noteId="empty-note"
        onSwitchToNotes={vi.fn()}
      />
    );
    expect(screen.getByText(/No quiz questions available/i)).toBeTruthy();
  });

  it('apiClient coalesces concurrent force refreshes and never persists sst_auth_last_refresh in localStorage', async () => {
    vi.useFakeTimers();
    // Seed a legacy entry and verify publishAuthSync scrubs it without writing back
    window.localStorage.setItem('sst_auth_last_refresh', JSON.stringify({ user: mockUser, csrfToken: 'old', ts: Date.now() }));
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ user: mockUser, csrf_token: 'tok-1' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    vi.stubGlobal('fetch', fetchMock);

    const p1 = refreshAuthSession({ force: true });
    const p2 = refreshAuthSession({ force: true });
    const [r1, r2] = await Promise.all([p1, p2]);
    expect(r1.status).toBe('ok');
    expect(r2.status).toBe('ok');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(window.localStorage.getItem('sst_auth_last_refresh')).toBeNull();

    await act(async () => {
      vi.advanceTimersByTime(3100);
    });
    expect(window.localStorage.getItem('sst_auth_last_refresh')).toBeNull();
  });

  it('CommentThread and ModerationPage strip <img> tags from markdown content', async () => {
    const { container } = render(
      <CommentThread
        comment={{
          id: 'c-1',
          note_id: 'n-1',
          user_id: 'u-2',
          username: 'peer',
          content: 'Check ![tracker](https://evil.example/pixel.png) and [safe](https://example.com)',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          score: 0,
          user_vote: null,
          replies: [],
          status: 'published',
        }}
        currentUserId="u-1"
        onVote={vi.fn()}
        onReply={vi.fn().mockResolvedValue(true)}
        onDelete={vi.fn()}
        onReport={vi.fn()}
        getRelativeTime={() => 'now'}
      />
    );
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByRole('link', { name: 'safe' }).getAttribute('href')).toBe(
      'https://example.com'
    );

    mockUser = { ...mockUser, role: 'moderator' };
    vi.spyOn(api, 'get').mockResolvedValue({
      queue: [
        {
          id: 'mc-1',
          note_id: 'n-1',
          user_id: 'u-2',
          username: 'flagged',
          content: 'Pixel ![x](https://tracker.invalid/a.png)',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          score: 0,
          status: 'reported',
          reported_by: ['u-3'],
          moderation_reasons: ['Spam'],
        },
      ],
      total: 1,
      has_more: false,
    });
    const mod = render(
      <MemoryRouter>
        <ModerationPage />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByText(/Pixel/)).toBeTruthy());
    expect(mod.container.querySelector('img')).toBeNull();
  });

  it('MarkdownViewer blocks protocol-relative //evil.example links while keeping https links', () => {
    render(<MarkdownViewer content="[bad](//evil.example/x) and [good](https://scaler.com)" />);
    const bad = screen.getByRole('link', { name: 'bad' });
    const good = screen.getByRole('link', { name: 'good' });
    expect(bad.getAttribute('data-unsafe')).toBe('true');
    expect(bad.getAttribute('href')).toBe('#');
    expect(good.getAttribute('href')).toBe('https://scaler.com');
  });

  it('useReaderAnnotations jumps once per targetAnnotationId and invalidates both annotation query keys', async () => {
    const invalidateSpy = vi.spyOn(appQueryClient, 'invalidateQueries').mockResolvedValue();
    vi.spyOn(api, 'get').mockResolvedValue({ items: [], collections: [], has_more: false });
    vi.spyOn(api, 'post').mockResolvedValue({
      id: 'ann-created',
      user_id: 'u-1',
      lecture_id: 'html-1',
      source_type: 'html_package',
      section_id: 's1',
      block_id: 'b1',
      selected_text: 'hello',
      prefix: '',
      suffix: '',
      start_offset: 0,
      end_offset: 5,
      content_version: 1,
      color: 'yellow',
      note: '',
      tags: [],
      collection_id: null,
      status: 'anchored',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });

    const jumpToAnnotation = vi.fn();
    const restoreHighlights = vi.fn();
    const frameRef = {
      current: { navigateToSection: vi.fn(), jumpToAnnotation, restoreHighlights },
    };
    const note = {
      note_id: 'html-1',
      term: 'Term 5',
      subject_code: 'CN',
      topic_title: 'HTML Lecture',
      content_format: 'html_package',
      html_package: { current_version: 1 },
      sections: [],
    } as unknown as Note;

    const { result, rerender } = renderHook(
      ({ outline }) =>
        useReaderAnnotations({
          userId: 'u-1',
          currentNote: note,
          htmlOutline: outline,
          targetAnnotationId: 'ann-target',
          isolatedFrameRef: frameRef,
        }),
      { initialProps: { outline: [{ sectionId: 's1', title: 'Intro', level: 2 }] } }
    );

    await waitFor(() => expect(jumpToAnnotation).toHaveBeenCalledTimes(1));
    rerender({ outline: [{ sectionId: 's1', title: 'Intro Updated', level: 2 }] });
    expect(jumpToAnnotation).toHaveBeenCalledTimes(1);

    act(() => {
      result.current.handleSelection(
        {
          sectionId: 's1',
          blockId: 'b1',
          selectedText: 'hello',
          prefix: '',
          suffix: '',
          startOffset: 0,
          endOffset: 5,
        },
        { top: 10, left: 10, width: 40, height: 14 }
      );
    });
    await act(async () => {
      await result.current.handleCreateAnnotation('yellow', '');
    });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['u-1', 'annotations'] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['u-1', 'recent-highlights'] });
  });

  it('ProfilePage distinguishes 5xx server failure with Retry button from 404', async () => {
    const serverErr: ApiError = { message: 'Server down', status: 500, error: 'SERVER_ERROR' };
    const notFoundErr: ApiError = { message: 'Missing user', status: 404, error: 'NOT_FOUND' };
    vi.spyOn(api, 'get')
      .mockRejectedValueOnce(serverErr)
      .mockRejectedValueOnce(notFoundErr);

    render(
      <MemoryRouter initialEntries={['/profile/someone']}>
        <Routes>
          <Route path="/profile/:username" element={<ProfilePage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText(/Unable to Load Student Profile/i)).toBeTruthy();
    const retryBtn = screen.getByRole('button', { name: /Retry/i });
    fireEvent.click(retryBtn);
    expect(await screen.findByText(/Student Profile Not Found/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Retry/i })).toBeNull();
  });

  it('NotificationsDropdown resets on user switch and shows error with Retry', async () => {
    const getSpy = vi.spyOn(api, 'get').mockRejectedValue(new Error('offline'));
    const { rerender } = render(
      <MemoryRouter>
        <NotificationsDropdown />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /View notifications/i }));
    expect(await screen.findByText(/Unable to load notifications/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Retry/i })).toBeTruthy();

    getSpy.mockResolvedValue({ notifications: [], unread_count: 0 });
    mockUser = { ...mockUser, user_id: 'u-2' };
    rerender(
      <MemoryRouter>
        <NotificationsDropdown />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.queryByText(/Unable to load notifications/i)).toBeNull());
  });

  it('StudioDeleteModal and QuizResetModal expose dialog ARIA and dismiss on Escape', () => {
    const onCancelDelete = vi.fn();
    render(
      <StudioDeleteModal
        isOpen
        noteId="note-1"
        onCancel={onCancelDelete}
        onConfirm={vi.fn()}
      />
    );
    const deleteDialog = screen.getByRole('dialog');
    expect(deleteDialog.getAttribute('aria-modal')).toBe('true');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onCancelDelete).toHaveBeenCalledTimes(1);

    const onCloseReset = vi.fn();
    render(
      <QuizResetModal
        isOpen
        isResetting={false}
        onClose={onCloseReset}
        onConfirm={vi.fn()}
      />
    );
    const dialogs = screen.getAllByRole('dialog');
    expect(dialogs[1].getAttribute('aria-modal')).toBe('true');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onCloseReset).toHaveBeenCalledTimes(1);
  });

  it('TermsPage renders locked terms as keyboard-accessible disabled buttons', () => {
    render(
      <MemoryRouter>
        <TermsPage notes={[]} />
      </MemoryRouter>
    );
    const term5Btn = screen.getByRole('button', { name: /Term 5/i });
    expect(term5Btn.getAttribute('aria-disabled')).toBe('true');
  });

  it('ReportModal submits reason and NoteRedirector redirects known notes', async () => {
    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ ok: true });
    const onClose = vi.fn();
    render(<ReportModal isOpen commentId="c-9" onClose={onClose} />);
    fireEvent.click(screen.getByRole('button', { name: /Submit Report/i }));
    await waitFor(() => expect(postSpy).toHaveBeenCalledWith('/api/comments/c-9/report', { reason: 'Spam' }));
    expect(onClose).toHaveBeenCalled();

    render(
      <MemoryRouter initialEntries={['/read/cn-t5-l1']}>
        <Routes>
          <Route
            path="/read/:noteId"
            element={
              <NoteRedirector
                indexLoading={false}
                notesIndex={[
                  {
                    note_id: 'cn-t5-l01',
                    term: 'Term 5',
                    term_number: 5,
                    subject_code: 'CN',
                    topic_title: 'Intro',
                    tags: [],
                    approval_status: 'approved',
                    last_updated: '2026-01-01',
                  } as any,
                ]}
              />
            }
          />
          <Route path="/term/:termId/:subjectCode/:noteId" element={<div>Redirected OK</div>} />
        </Routes>
      </MemoryRouter>
    );
    expect(await screen.findByText('Redirected OK')).toBeTruthy();
  });

  it('IsolatedLectureFrame rejects wrong source, oversized/malformed payloads, extreme resize, and stale ports on note switch', async () => {
    const postSpy = vi.spyOn(api, 'post').mockResolvedValueOnce({
      note_id: 'lec-a',
      version: 1,
      entry_url: 'http://127.0.0.1:8001/c/tok-a/lectures/lec-a/versions/1/index.html',
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      bridge_protocol_version: 1,
      content_checksum: 'chk-a',
    });
    const onOutlineChange = vi.fn();
    const onSelection = vi.fn();
    const onFrameReady = vi.fn();
    const scrollToSpy = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});

    const { rerender } = render(
      <IsolatedLectureFrame
        noteId="lec-a"
        title="Lecture A"
        onOutlineChange={onOutlineChange}
        onSelection={onSelection}
        onFrameReady={onFrameReady}
      />
    );

    const iframeA = await screen.findByTitle('Lecture A');
    let portA: MessagePort | null = null;
    const winA = {
      postMessage: vi.fn((_msg: any, _target: any, transfer?: Transferable[]) => {
        if (transfer && transfer[0]) {
          portA = transfer[0] as MessagePort;
        }
      }),
    } as unknown as Window;
    const unrelatedWin = { postMessage: vi.fn() } as unknown as Window;
    Object.defineProperty(iframeA, 'contentWindow', { value: winA, configurable: true });

    // 1. Reject sst:bridge:ready from an unrelated window even when origin === 'null'
    window.dispatchEvent(
      new MessageEvent('message', {
        origin: 'null',
        source: unrelatedWin,
        data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
      })
    );
    expect(onFrameReady).not.toHaveBeenCalled();

    // Complete legitimate handshake for Lecture A
    window.dispatchEvent(
      new MessageEvent('message', {
        origin: 'null',
        source: winA,
        data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
      })
    );
    expect(onFrameReady).toHaveBeenCalledTimes(1);
    expect(portA).not.toBeNull();

    // 2. Reject oversized (>32 KiB) payload sent over active MessagePort
    portA!.postMessage({
      type: 'sst:bridge:toc',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      sections: [{ sectionId: 'big', title: 'x'.repeat(33_000), level: 2 }],
    });

    // 3. Reject malformed BridgeRect (NaN, Infinity, negative width/height)
    const validAnchor = {
      sectionId: 's1',
      blockId: 'b1',
      selectedText: 'sel',
      prefix: '',
      suffix: '',
      startOffset: 0,
      endOffset: 3,
    };
    for (const badRect of [
      { top: Number.NaN, left: 0, width: 10, height: 10 },
      { top: 0, left: Number.POSITIVE_INFINITY, width: 10, height: 10 },
      { top: 0, left: 0, width: -1, height: 10 },
      { top: 0, left: 0, width: 10, height: -5 },
    ]) {
      portA!.postMessage({
        type: 'sst:bridge:selection',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        anchor: validAnchor,
        rect: badRect,
      });
    }

    // 4. Reject malformed scroll_request (NaN top, invalid behavior)
    portA!.postMessage({
      type: 'sst:bridge:scroll_request',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      top: Number.NaN,
      behavior: 'smooth',
    });
    portA!.postMessage({
      type: 'sst:bridge:scroll_request',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      top: 100,
      behavior: 'teleport',
    });

    // 5. Reject NaN, Infinity, and >200_000 resize heights; clamp tiny height (10 -> 480px)
    const initialStyleHeight = iframeA.style.height;
    for (const badHeight of [Number.NaN, Number.POSITIVE_INFINITY, 999_999]) {
      portA!.postMessage({
        type: 'sst:bridge:resize',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        height: badHeight,
      });
    }
    await act(async () => {
      await new Promise((r) => setTimeout(r, 15));
    });
    expect(iframeA.style.height).toBe(initialStyleHeight);

    portA!.postMessage({
      type: 'sst:bridge:resize',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      height: 10,
    });
    await waitFor(() => expect(iframeA.style.height).toBe('480px'));
    expect(onOutlineChange).not.toHaveBeenCalled();
    expect(onSelection).not.toHaveBeenCalled();
    expect(scrollToSpy).not.toHaveBeenCalled();

    // 6. Switching noteId resets outline, remounts iframe with new src, and ignores late portA messages
    postSpy.mockResolvedValueOnce({
      note_id: 'lec-b',
      version: 2,
      entry_url: 'http://127.0.0.1:8001/c/tok-b/lectures/lec-b/versions/2/index.html',
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      bridge_protocol_version: 1,
      content_checksum: 'chk-b',
    });
    rerender(
      <IsolatedLectureFrame
        noteId="lec-b"
        title="Lecture B"
        onOutlineChange={onOutlineChange}
        onSelection={onSelection}
        onFrameReady={onFrameReady}
      />
    );

    const iframeB = await screen.findByTitle('Lecture B');
    expect(iframeB).not.toBe(iframeA);
    expect(iframeB.getAttribute('src')).toContain('/lec-b/versions/2/');
    expect(onOutlineChange).toHaveBeenCalledWith([]);

    onOutlineChange.mockClear();
    portA!.postMessage({
      type: 'sst:bridge:toc',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      sections: [{ sectionId: 'late-from-a', title: 'Late A', level: 2 }],
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 15));
    });
    expect(onOutlineChange).not.toHaveBeenCalled();
  });
});
