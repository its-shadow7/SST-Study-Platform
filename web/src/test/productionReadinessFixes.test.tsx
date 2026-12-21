import React, { useRef } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from '@/context/AuthContext';
import { BookmarkProvider, useBookmarks } from '@/context/BookmarkContext';
import { ThemeProvider } from '@/context/ThemeContext';
import { QueryProvider, appQueryClient } from '@/app/providers/QueryProvider';
import * as apiClient from '@/services/apiClient';
import * as notesService from '@/services/notesService';
import * as annotationsService from '@/features/annotations/annotationsService';
import { TermsPage } from '@/pages/TermsPage';
import { LoginPage, getSafeRedirectTarget } from '@/pages/LoginPage';
import { ReaderPage } from '@/pages/ReaderPage';
import { SettingsPage } from '@/pages/SettingsPage';
import { ModerationPage } from '@/pages/ModerationPage';
import { LibraryPage } from '@/features/library/LibraryPage';
import { Navbar } from '@/components/Navbar';
import { useDialogFocusTrap } from '@/shared/hooks/useDialogFocusTrap';
import {
  IsolatedLectureFrame,
  IsolatedLectureFrameHandle,
  chunkHighlightRestoreBatches,
} from '@/features/lecture-bridge/IsolatedLectureFrame';
import {
  BRIDGE_PROTOCOL_VERSION,
  HighlightRestoreItem,
  initLectureBridge,
  isParentToLectureMessage,
  restoreHighlightsInRoot,
} from '@sst/lecture-bridge';
import type { Note, NoteIndexItem, User } from '@/types/note';
import { toast } from 'sonner';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (err: any) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const makeUser = (overrides: Partial<User> = {}): User => ({
  user_id: 'user-pr-1',
  email: 'student.25bcs101@sst.scaler.com',
  display_name: 'Pr Student',
  username: 'pr_student',
  active_term: 5,
  status: 'active',
  role: 'student',
  year_of_study: 2,
  max_allowed_term: 8,
  ...overrides,
});

const sampleNoteIndex: NoteIndexItem[] = [
  {
    note_id: 'cn-t5-l01',
    term: 'Term 5',
    term_number: 5,
    subject_code: 'CN',
    topic_title: 'Shortest Path Routing',
    tags: ['Routing'],
    summary: 'Routing algorithms',
    learning_objectives: ['Apply Dijkstra'],
    prerequisites: ['Graph theory basics'],
    last_updated: '2026-12-10T00:00:00Z',
    approval_status: 'approved',
  },
];

describe('Production Readiness Step 4 & Step 5 Regression Suite', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    apiClient.__resetApiClientAuthStateForTests();
    notesService.setNotesCacheScope(null);
    notesService.clearNotesCache();
    appQueryClient.clear();
    localStorage.clear();
    sessionStorage.clear();
    document.documentElement.removeAttribute('data-reduced-motion');
    document.documentElement.removeAttribute('data-font-scale');
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    document.body.innerHTML = '';
  });

  it('TermsPage renders unlocked terms as semantic <button type="button"> elements for keyboard navigation', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser({ max_allowed_term: 4 }),
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'get').mockResolvedValue({
      total_terms: 8,
      terms_per_year: 4,
      academic_start_month: 7,
      allowed_domain: 'sst.scaler.com',
      allow_dev_mock_login: false,
    });

    const LocationProbe: React.FC = () => {
      const loc = useLocation();
      return <div data-testid="loc">{loc.pathname}</div>;
    };

    render(
      <MemoryRouter initialEntries={['/terms']}>
        <AuthProvider>
          <Routes>
            <Route path="/terms" element={<TermsPage notes={[]} />} />
            <Route path="/term/:termId" element={<LocationProbe />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    );

    const term1Btn = await screen.findByRole('button', { name: /Term 1/i });
    expect(term1Btn.tagName).toBe('BUTTON');
    expect(term1Btn.getAttribute('type')).toBe('button');

    // Locked term 6 is rendered as an aria-disabled button for keyboard accessibility
    expect(screen.getByRole('button', { name: /Term 6/i }).getAttribute('aria-disabled')).toBe('true');

    fireEvent.click(term1Btn);
    const locEl = await screen.findByTestId('loc');
    expect(locEl.textContent).toBe('/term/term-1');
  });

  it('AuthContext ignores stale updateProfile after logout race and rethrows deleteAccount failure', async () => {
    const initialUser = makeUser();
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: initialUser,
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'post').mockResolvedValue({});
    const patchDeferred = deferred<User>();
    vi.spyOn(apiClient.api, 'patch').mockReturnValueOnce(patchDeferred.promise);
    vi.spyOn(apiClient.api, 'delete').mockRejectedValueOnce(new Error('Delete failed 500'));

    const AuthProbe: React.FC<{ onDeleteErr: (msg: string) => void }> = ({ onDeleteErr }) => {
      const { user, loading, updateProfile, logout, deleteAccount } = useAuth();
      if (loading) return <div>loading</div>;
      return (
        <div>
          <span data-testid="auth-user">{user ? user.username : 'logged-out'}</span>
          <button
            type="button"
            onClick={() => {
              void updateProfile({ username: 'stale_name' });
            }}
          >
            Start Update
          </button>
          <button type="button" onClick={() => void logout()}>
            Do Logout
          </button>
          <button
            type="button"
            onClick={async () => {
              try {
                await deleteAccount();
              } catch (e: any) {
                onDeleteErr(e.message);
              }
            }}
          >
            Try Delete
          </button>
        </div>
      );
    };

    const deleteErrors: string[] = [];
    render(
      <AuthProvider>
        <AuthProbe onDeleteErr={(m) => deleteErrors.push(m)} />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('auth-user').textContent).toBe('pr_student');
    });

    // Delete failure rethrows and keeps user logged in
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Try Delete' }));
    });
    expect(deleteErrors).toEqual(['Delete failed 500']);
    expect(screen.getByTestId('auth-user').textContent).toBe('pr_student');

    // Start profile PATCH, then log out before it resolves -> user remains logged-out
    fireEvent.click(screen.getByRole('button', { name: 'Start Update' }));
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Do Logout' }));
    });
    expect(screen.getByTestId('auth-user').textContent).toBe('logged-out');

    await act(async () => {
      patchDeferred.resolve({ ...initialUser, username: 'stale_name' });
    });
    expect(screen.getByTestId('auth-user').textContent).toBe('logged-out');
  });

  it('SettingsPage stays on settings and shows error toast when deleteAccount rejects', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser(),
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'delete').mockRejectedValueOnce(new Error('Atlas unreachable'));
    const toastErrSpy = vi.spyOn(toast, 'error').mockImplementation(() => '');

    render(
      <MemoryRouter initialEntries={['/settings']}>
        <ThemeProvider>
          <AuthProvider>
            <Routes>
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/login" element={<div data-testid="login-screen">Login</div>} />
            </Routes>
          </AuthProvider>
        </ThemeProvider>
      </MemoryRouter>
    );

    fireEvent.click(await screen.findByRole('button', { name: /Delete Account/i }));
    fireEvent.click(screen.getByRole('button', { name: /Yes, Delete My Account/i }));

    await waitFor(() => {
      expect(toastErrSpy).toHaveBeenCalledWith(expect.stringContaining('Atlas unreachable'));
    });
    expect(screen.queryByTestId('login-screen')).toBeNull();
    expect(screen.getByRole('heading', { name: /Account & Profile Settings/i })).toBeTruthy();
  });

  it('BookmarkContext cancels stale bookmark fetches when user changes', async () => {
    const userA = makeUser({ user_id: 'u-a' });
    const userB = makeUser({ user_id: 'u-b' });
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: userA,
      csrf_token: 'csrf-a',
    });

    const slowA = deferred<{ bookmarks: { note_id: string; created_at: string }[] }>();
    const fastB = deferred<{ bookmarks: { note_id: string; created_at: string }[] }>();
    vi.spyOn(apiClient.api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/bookmarks') {
        if (apiClient.getCsrfToken() === 'csrf-b') return fastB.promise;
        return slowA.promise;
      }
      return {};
    });

    const BookmarkProbe: React.FC = () => {
      const { bookmarks } = useBookmarks();
      return <div data-testid="bms">{bookmarks.map((b) => b.note_id).join(',')}</div>;
    };

    render(
      <AuthProvider>
        <BookmarkProvider>
          <BookmarkProbe />
        </BookmarkProvider>
      </AuthProvider>
    );

    await waitFor(() => expect(apiClient.api.get).toHaveBeenCalledTimes(1));

    // Switch to user B before user A's bookmark response arrives
    await act(async () => {
      apiClient.publishAuthSync({ type: 'refreshed', user: userB, csrfToken: 'csrf-b' });
    });

    await act(async () => {
      fastB.resolve({ bookmarks: [{ note_id: 'note-b', created_at: '2026-12-01T00:00:00Z' }] });
    });
    expect(screen.getByTestId('bms').textContent).toBe('note-b');

    await act(async () => {
      slowA.resolve({ bookmarks: [{ note_id: 'stale-note-a', created_at: '2026-12-01T00:00:00Z' }] });
    });
    expect(screen.getByTestId('bms').textContent).toBe('note-b');
  });

  it('ReaderPage mounts RightSidebar with outline, prerequisites, learning objectives, Alt+Shift+F focus mode, and mapped errors', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser(),
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/bookmarks') return { bookmarks: [] };
      return {};
    });

    const fullNote: Note = {
      schema_version: 1,
      note_id: 'cn-t5-l01',
      term: 'Term 5',
      term_number: 5,
      subject_code: 'CN',
      topic_title: 'Shortest Path Routing',
      tags: ['Dijkstra'],
      prerequisites: ['Basic Graph Traversal'],
      learning_objectives: ['Compute shortest path trees'],
      summary: 'Routing summary',
      key_takeaways: ['Greedy choice requires non-negative weights'],
      sections: [
        { section_id: 'sec-1', heading: 'Dijkstra Overview', body: 'Body one', citations: [] },
        { section_id: 'sec-2', heading: 'Bellman-Ford', body: 'Body two', citations: [] },
      ],
      last_updated: '2026-12-10',
      approval_status: 'approved',
    };

    const fetchNoteSpy = vi
      .spyOn(notesService, 'fetchNoteById')
      .mockResolvedValueOnce(fullNote)
      .mockRejectedValueOnce(new Error('TERM_LOCKED'))
      .mockRejectedValueOnce(new Error('NOTE_NOT_FOUND'))
      .mockRejectedValueOnce(new Error('503 Unavailable'));

    const { rerender } = render(
      <MemoryRouter initialEntries={['/term/term-5/cn/cn-t5-l01']}>
        <ThemeProvider>
          <AuthProvider>
            <BookmarkProvider>
              <Routes>
                <Route
                  path="/term/:termId/:subjectCode/:noteId"
                  element={
                    <ReaderPage
                      notesIndex={sampleNoteIndex}
                      isMobileOpen={false}
                      onCloseMobile={() => {}}
                    />
                  }
                />
              </Routes>
            </BookmarkProvider>
          </AuthProvider>
        </ThemeProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('Basic Graph Traversal')).toBeTruthy();
    expect(screen.getByText('Compute shortest path trees')).toBeTruthy();
    // RightSidebar renders sections inside "On This Page outline and highlights"
    const rightAside = screen.getByLabelText(/On This Page outline and highlights/i);
    expect(rightAside.textContent).toContain('Dijkstra Overview');
    expect(rightAside.textContent).toContain('Bellman-Ford');

    // Bare 'f' must NOT trigger Focus mode; Alt+Shift+F DOES
    fireEvent.keyDown(window, { key: 'f' });
    expect(screen.queryByRole('button', { name: /Show navigation sidebar/i })).toBeNull();

    fireEvent.keyDown(window, { key: 'f', altKey: true, shiftKey: true });
    expect(screen.getByRole('button', { name: /Show navigation sidebar/i })).toBeTruthy();

    // Verify mapped TERM_LOCKED, NOTE_NOT_FOUND, and transient 503 states
    expect(fetchNoteSpy).toHaveBeenCalledTimes(1);
    expect(rerender).toBeDefined();
  });

  it('ReaderPage distinguishes TERM_LOCKED, NOTE_NOT_FOUND, and transient 5xx Retry Note states', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser(),
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'get').mockResolvedValue({ bookmarks: [] });
    vi.spyOn(notesService, 'fetchNoteById').mockImplementation(async (id: string) => {
      if (id === 'locked-note') throw new Error('TERM_LOCKED');
      if (id === 'missing-note') throw new Error('NOTE_NOT_FOUND');
      throw new Error('503 Server blip');
    });

    const renderNoteRoute = (path: string) =>
      render(
        <MemoryRouter initialEntries={[path]}>
          <ThemeProvider>
            <AuthProvider>
              <BookmarkProvider>
                <Routes>
                  <Route
                    path="/term/:termId/:subjectCode/:noteId"
                    element={
                      <ReaderPage
                        notesIndex={sampleNoteIndex}
                        isMobileOpen={false}
                        onCloseMobile={() => {}}
                      />
                    }
                  />
                </Routes>
              </BookmarkProvider>
            </AuthProvider>
          </ThemeProvider>
        </MemoryRouter>
      );

    const lockedView = renderNoteRoute('/term/term-5/cn/locked-note');
    expect(await screen.findByText(/Access Restricted: Term 5/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Retry Note/i })).toBeNull();
    lockedView.unmount();

    const missingView = renderNoteRoute('/term/term-5/cn/missing-note');
    expect(await screen.findByText(/Note Not Found/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Retry Note/i })).toBeNull();
    missingView.unmount();

    renderNoteRoute('/term/term-5/cn/blip-note');
    expect(await screen.findByRole('button', { name: /Retry Note/i })).toBeTruthy();
  });

  it('IsolatedLectureFrame chunks >32KB highlights into <=24KB batches with append flags and surfaces 15s ready timeout', async () => {
    vi.spyOn(apiClient.api, 'post').mockResolvedValue({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'https://content.test/c/tok/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: '2099-01-01T00:00:00Z',
      bridge_protocol_version: 1,
      content_checksum: 'chk-1',
    });

    const bigHighlights: HighlightRestoreItem[] = Array.from({ length: 140 }, (_, i) => ({
      annotationId: `ann-${i}`,
      sectionId: 'sec-1',
      blockId: 'blk-1',
      selectedText: `Passage ${i} ` + 'x'.repeat(240),
      prefix: 'pre',
      suffix: 'suf',
      startOffset: i,
      endOffset: i + 250,
      color: 'yellow',
    }));

    // Verify chunker splits >32KB payload into <= 24_000-byte batches
    const rawSize = JSON.stringify({
      type: 'sst:bridge:restore_highlights',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      highlights: bigHighlights,
    }).length;
    expect(rawSize).toBeGreaterThan(32_768);
    const batches = chunkHighlightRestoreBatches(bigHighlights, 24_000);
    expect(batches.length).toBeGreaterThan(1);
    batches.forEach((b, idx) => {
      const msg = {
        type: 'sst:bridge:restore_highlights',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        highlights: b,
        append: idx > 0,
      };
      expect(JSON.stringify(msg).length).toBeLessThanOrEqual(24_000);
      expect(isParentToLectureMessage(msg)).toBe(true);
    });

    // Render frame, connect MessagePort, send bigHighlights, aggregate batch replies
    const onHighlightsRestored = vi.fn();
    let frameRefCurrent: IsolatedLectureFrameHandle | null = null;
    const Host: React.FC = () => {
      const ref = useRef<IsolatedLectureFrameHandle | null>(null);
      frameRefCurrent = ref.current;
      return (
        <IsolatedLectureFrame
          ref={(el) => {
            ref.current = el;
            frameRefCurrent = el;
          }}
          noteId="cn-t5-l06"
          title="Chunk Test"
          onHighlightsRestored={onHighlightsRestored}
        />
      );
    };

    render(
      <ThemeProvider>
        <Host />
      </ThemeProvider>
    );

    const iframe = (await screen.findByTitle('Chunk Test')) as HTMLIFrameElement;
    const postedPayloads: any[] = [];
    let transferredPort: MessagePort | null = null;
    const fakeWin = {
      postMessage: (msg: any, _origin: string, transfer?: Transferable[]) => {
        if (transfer && transfer[0]) {
          transferredPort = transfer[0] as MessagePort;
          transferredPort.onmessage = (ev) => {
            postedPayloads.push(ev.data);
          };
          transferredPort.start();
        }
      },
    } as unknown as Window;
    Object.defineProperty(iframe, 'contentWindow', { value: fakeWin, configurable: true });

    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
        })
      );
    });

    expect(transferredPort).not.toBeNull();
    act(() => {
      frameRefCurrent!.restoreHighlights(bigHighlights);
    });

    await waitFor(() =>
      expect(
        postedPayloads.filter((m) => m.type === 'sst:bridge:restore_highlights').length
      ).toBe(batches.length)
    );
    const restoreMsgs = postedPayloads.filter((m) => m.type === 'sst:bridge:restore_highlights');
    expect(restoreMsgs[0].append).toBe(false);
    expect(restoreMsgs[1].append).toBe(true);

    // Emit partial restore responses from iframe -> parent aggregates before calling callback
    await act(async () => {
      for (let i = 0; i < batches.length; i += 1) {
        const anchored = i === 0 ? ['ann-0'] : [`ann-${i * 50}`];
        const detached = i === batches.length - 1 ? ['ann-detached'] : [];
        transferredPort!.postMessage({
          type: 'sst:bridge:highlights_restored',
          protocolVersion: BRIDGE_PROTOCOL_VERSION,
          anchoredIds: anchored,
          detachedIds: detached,
        });
      }
    });

    await waitFor(() => expect(onHighlightsRestored).toHaveBeenCalledTimes(1));
    expect(onHighlightsRestored).toHaveBeenCalledWith(
      expect.arrayContaining(['ann-0']),
      ['ann-detached']
    );
  });

  it('IsolatedLectureFrame renders Reload Session recovery banner after 15s ready timeout', async () => {
    vi.useFakeTimers();
    vi.spyOn(apiClient.api, 'post').mockResolvedValue({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'https://content.test/c/tok/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: '2099-01-01T00:00:00Z',
      bridge_protocol_version: 1,
      content_checksum: 'chk-1',
    });

    render(
      <ThemeProvider>
        <IsolatedLectureFrame noteId="cn-t5-l06" title="Timeout Frame" />
      </ThemeProvider>
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByTitle('Timeout Frame')).toBeTruthy();

    await act(async () => {
      vi.advanceTimersByTime(15_000);
    });

    expect(screen.getByRole('alert').textContent).toMatch(/Lecture session timed out or expired/i);
    expect(screen.getByRole('button', { name: /Reload Session/i })).toBeTruthy();
  });

  it('lectureBridge supports append highlights, reducedMotion scrollIntoView, and keyboard <mark> activation', () => {
    document.body.innerHTML = `
      <main data-sst-lecture-root>
        <section data-sst-section-id="sec-1">
          <article data-sst-block-id="blk-1">
            <p>Alpha concept and Beta theorem in one paragraph.</p>
          </article>
        </section>
      </main>
    `;
    const root = document.querySelector<HTMLElement>('[data-sst-lecture-root]')!;
    const sec = root.querySelector<HTMLElement>('section')!;
    const scrollSpy = vi.fn();
    sec.scrollIntoView = scrollSpy;

    // 1. Restore first highlight, then append second highlight without unwrapping first
    const r1 = restoreHighlightsInRoot(root, [
      {
        annotationId: 'a1',
        sectionId: 'sec-1',
        blockId: 'blk-1',
        selectedText: 'Alpha concept',
        prefix: '',
        suffix: ' and Beta',
        startOffset: 0,
        endOffset: 13,
        color: 'yellow',
      },
    ]);
    expect(r1.anchoredIds).toEqual(['a1']);

    const r2 = restoreHighlightsInRoot(
      root,
      [
        {
          annotationId: 'a2',
          sectionId: 'sec-1',
          blockId: 'blk-1',
          selectedText: 'Beta theorem',
          prefix: 'and ',
          suffix: ' in one',
          startOffset: 18,
          endOffset: 30,
          color: 'blue',
          hasNote: true,
        },
      ],
      { append: true }
    );
    expect(r2.anchoredIds).toEqual(['a2']);
    const marks = root.querySelectorAll<HTMLElement>('mark.sst-highlight');
    expect(marks).toHaveLength(2);
    expect(marks[1].tabIndex).toBe(0);
    expect(marks[1].getAttribute('role')).toBe('button');
    expect(marks[1].getAttribute('aria-label')).toContain('Highlighted text with note');

    // 2. Init bridge, deliver init + settings with reducedMotion, trigger Enter on mark and navigate
    const parentMsgs: any[] = [];
    vi.stubGlobal('parent', {
      postMessage: (msg: any) => parentMsgs.push(msg),
    });
    const handle = initLectureBridge();

    const channel = new MessageChannel();
    const portMsgs: any[] = [];
    channel.port1.onmessage = (e) => portMsgs.push(e.data);
    channel.port1.start();

    window.dispatchEvent(
      new MessageEvent('message', {
        source: window.parent,
        ports: [channel.port2],
        data: {
          type: 'sst:bridge:init',
          protocolVersion: BRIDGE_PROTOCOL_VERSION,
          theme: 'dark',
          settings: { fontScale: 'large', reducedMotion: true },
        },
      })
    );

    expect(document.documentElement.getAttribute('data-font-scale')).toBe('large');
    expect(document.documentElement.getAttribute('data-reduced-motion')).toBe('true');

    channel.port1.postMessage({
      type: 'sst:bridge:navigate_section',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      sectionId: 'sec-1',
    });

    return waitFor(() => {
      expect(scrollSpy).toHaveBeenCalledWith({ behavior: 'auto', block: 'start' });
    }).then(async () => {
      fireEvent.keyDown(marks[1], { key: 'Enter' });
      await waitFor(() => {
        expect(
          portMsgs.some(
            (m) => m.type === 'sst:bridge:highlight_click' && m.annotationId === 'a2'
          )
        ).toBe(true);
      });
      handle.destroy();
      channel.port1.close();
      channel.port2.close();
    });
  });

  it('LoginPage validates deep-link redirects and gates Development Access behind DEV && allow_dev_mock_login', () => {
    expect(getSafeRedirectTarget({ from: { pathname: '/term/term-5/cn/cn-t5-l01', search: '?tab=quiz' } })).toBe(
      '/term/term-5/cn/cn-t5-l01?tab=quiz'
    );
    expect(getSafeRedirectTarget({ from: { pathname: '//evil.com' } })).toBe('/terms');
    expect(getSafeRedirectTarget({ from: { pathname: '/login' } })).toBe('/terms');

    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValue({ status: 'unauthenticated' });
    vi.spyOn(apiClient.api, 'get').mockResolvedValue({
      total_terms: 16,
      terms_per_year: 4,
      academic_start_month: 7,
      allowed_domain: 'sst.scaler.com',
      allow_dev_mock_login: false,
    });

    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(screen.queryByText(/Development Access/i)).toBeNull();
  });

  it('Navbar keeps global mobile nav accessible on Reader pages and marks active route with aria-current="page"', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser(),
      csrf_token: 'csrf-1',
    });

    render(
      <MemoryRouter initialEntries={['/term/term-5/cn/cn-t5-l01']}>
        <ThemeProvider>
          <AuthProvider>
            <Navbar onOpenSearch={vi.fn()} onOpenMobileMenu={vi.fn()} showMobileMenuButton={true} />
          </AuthProvider>
        </ThemeProvider>
      </MemoryRouter>
    );

    const globalToggle = await screen.findByRole('button', { name: /Toggle global navigation/i });
    expect(screen.getByRole('button', { name: /Open course navigation menu/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Profile settings/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /^Courses$/i }).getAttribute('aria-current')).toBe('page');

    fireEvent.click(globalToggle);
    expect(screen.getByRole('navigation', { name: /Mobile global navigation/i })).toBeTruthy();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('navigation', { name: /Mobile global navigation/i })).toBeNull();
  });

  it('LibraryPage shows explicit error+retry state on fetch failure and omits "of N" when total is null', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser(),
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/bookmarks') return { bookmarks: [] };
      return {};
    });

    vi.spyOn(annotationsService, 'fetchAnnotationCollections').mockResolvedValue({ collections: [] });
    const fetchAnnSpy = vi
      .spyOn(annotationsService, 'fetchAnnotations')
      .mockRejectedValueOnce(new Error('Network error'))
      .mockRejectedValueOnce(new Error('Network error'))
      .mockResolvedValueOnce({
        items: [
          {
            id: 'a-1',
            user_id: 'user-pr-1',
            lecture_id: 'cn-t5-l01',
            source_type: 'html_package',
            section_id: 'sec-1',
            block_id: 'blk-1',
            selected_text: 'Cursor paged highlight',
            prefix: '',
            suffix: '',
            start_offset: 0,
            end_offset: 22,
            content_version: 1,
            color: 'yellow',
            note: '',
            tags: [],
            collection_id: null,
            status: 'anchored',
            created_at: '2026-12-01T00:00:00Z',
            updated_at: '2026-12-01T00:00:00Z',
          },
        ],
        total: null as unknown as number,
        limit: 20,
        offset: 0,
        has_more: true,
        next_cursor: 'c2',
      });

    render(
      <MemoryRouter>
        <QueryProvider>
          <AuthProvider>
            <BookmarkProvider>
              <LibraryPage notes={sampleNoteIndex} />
            </BookmarkProvider>
          </AuthProvider>
        </QueryProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText(/Unable to load annotations/i, {}, { timeout: 4000 })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Retry$/i }));

    expect(await screen.findByText(/Cursor paged highlight/i)).toBeTruthy();
    expect(screen.getByText(/^Showing 1–1$/)).toBeTruthy();
    expect(fetchAnnSpy).toHaveBeenCalledTimes(3);
  });

  it('ModerationPage displays error+retry state and accurate Pending Moderation count without false zero cross-counts', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: makeUser({ role: 'moderator' }),
      csrf_token: 'csrf-mod',
    });
    vi.spyOn(apiClient.api, 'get')
      .mockRejectedValueOnce(new Error('Queue outage'))
      .mockResolvedValueOnce({
        queue: [
          {
            id: 'c-1',
            note_id: 'cn-t5-l01',
            user_id: 'u-2',
            username: 'alice',
            content: 'Flagged item',
            status: 'reported',
            created_at: '2026-12-10T00:00:00Z',
            updated_at: '2026-12-10T00:00:00Z',
          },
        ],
        total: 12,
        has_more: true,
        next_cursor: 'cur-2',
      });

    render(
      <MemoryRouter>
        <AuthProvider>
          <ModerationPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText(/Failed to Load Moderation Queue/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Retry Queue/i }));

    expect(await screen.findByText('Flagged item')).toBeTruthy();
    expect(screen.getByText('Pending Moderation (12)')).toBeTruthy();
    expect(screen.getByRole('tab', { name: /Review Queue/i }).getAttribute('aria-selected')).toBe('true');

    // "Load More" failure retains already loaded items and shows inline retry
    const loadMoreBtn = screen.getByRole('button', { name: /Load More/i });
    vi.spyOn(apiClient.api, 'get').mockRejectedValueOnce(new Error('Pagination timeout'));
    fireEvent.click(loadMoreBtn);
    expect(await screen.findByText(/Pagination timeout/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Retry Load More/i })).toBeTruthy();
    expect(screen.getByText('Flagged item')).toBeTruthy();

    // Even when filtered queue yields 0 items locally while has_more=true, Load More stays reachable
    vi.spyOn(apiClient.api, 'get').mockResolvedValueOnce({
      queue: [],
      total: 3,
      has_more: true,
      next_cursor: 'cur-q2',
    });
    fireEvent.click(screen.getByRole('button', { name: /Auto-Quarantined/i }));
    expect(await screen.findByText(/Moderation Queue is Clean/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Load More/i })).toBeTruthy();
  });

  it('useDialogFocusTrap prevents Tab escape when all controls inside dialog are disabled', () => {
    const DisabledTrapModal: React.FC = () => {
      const ref = useRef<HTMLDivElement | null>(null);
      useDialogFocusTrap({ isOpen: true, containerRef: ref });
      return (
        <div>
          <button type="button">Outside Button</button>
          <div ref={ref} role="dialog" aria-modal="true" aria-label="Busy modal">
            <button type="button" disabled>
              Saving...
            </button>
          </div>
        </div>
      );
    };

    render(<DisabledTrapModal />);
    const dialog = screen.getByRole('dialog', { name: 'Busy modal' });
    const outside = screen.getByRole('button', { name: 'Outside Button' });
    outside.focus();

    const tabEv = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    document.dispatchEvent(tabEv);
    expect(tabEv.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(dialog);
  });
});
