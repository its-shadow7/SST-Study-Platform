import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import { AuthProvider, useAuth } from '@/context/AuthContext';
import { __resetApiClientAuthStateForTests, api } from '@/services/apiClient';
import {
  clearNotesCache,
  fetchNoteById,
  fetchNotesIndex,
  setNotesCacheScope,
} from '@/services/notesService';

function deferred<T>() {
  let resolve!: (val: T) => void;
  let reject!: (err: any) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const AuthCacheProbe: React.FC = () => {
  const { user, loading, loginWithGoogle, logout } = useAuth();
  if (loading) return <div>loading</div>;
  return (
    <div>
      <span data-testid="active-user">{user?.user_id || 'anon'}</span>
      <button type="button" onClick={() => void loginWithGoogle('tok-a')}>
        Login A
      </button>
      <button type="button" onClick={() => void loginWithGoogle('tok-b')}>
        Login B
      </button>
      <button type="button" onClick={() => void logout()}>
        Logout
      </button>
    </div>
  );
};

describe('Frontend notes cache isolation (Priority 1A)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    __resetApiClientAuthStateForTests();
    sessionStorage.clear();
    setNotesCacheScope(null);
    clearNotesCache();
  });

  const userA = {
    user_id: 'user-a',
    email: 'alice.25bcs1@sst.scaler.com',
    display_name: 'Alice',
    username: 'alice',
    active_term: 5,
    max_allowed_term: 8,
    status: 'active',
    role: 'student' as const,
  };

  const userB = {
    user_id: 'user-b',
    email: 'bob.26bcs1@sst.scaler.com',
    display_name: 'Bob',
    username: 'bob',
    active_term: 1,
    max_allowed_term: 4,
    status: 'active',
    role: 'student' as const,
  };

  it('scopes cached notes and catalogue index by authenticated principal and rejects cross-account reuse', async () => {
    vi.spyOn(api, 'post').mockImplementation(async (url: string, body?: any) => {
      if (url === '/api/auth/refresh') throw new Error('unauthenticated');
      if (url === '/api/auth/google') {
        if (body?.id_token === 'tok-a') return { user: userA, csrf_token: 'csrf-a' };
        if (body?.id_token === 'tok-b') return { user: userB, csrf_token: 'csrf-b' };
      }
      return {};
    });

    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url.startsWith('/api/notes?')) {
        const activeUser = screen.getByTestId('active-user').textContent;
        if (activeUser === 'user-a') {
          return [{ note_id: 'cn-t5-l02', topic_title: 'User A Term 5 Note', term: 'Term 5', subject_code: 'CN' }];
        }
        return [{ note_id: 'cn-t1-l01', topic_title: 'User B Term 1 Note', term: 'Term 1', subject_code: 'CN' }];
      }
      if (url === '/api/notes/cn-t5-l02') {
        const activeUser = screen.getByTestId('active-user').textContent;
        if (activeUser === 'user-b') {
          const err: any = new Error('Forbidden');
          err.status = 403;
          throw err;
        }
        return {
          note_id: 'cn-t5-l02',
          topic_title: 'Secret Term 5 Note for A',
          term: 'Term 5',
          subject_code: 'CN',
          summary: 'A',
          sections: [],
          last_updated: '2026-01-01',
        };
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    render(
      <AuthProvider>
        <AuthCacheProbe />
      </AuthProvider>
    );

    await waitFor(() => expect(screen.getByTestId('active-user').textContent).toBe('anon'));

    // Sign in as User A and populate cache
    await act(async () => {
      screen.getByText('Login A').click();
    });
    expect(screen.getByTestId('active-user').textContent).toBe('user-a');

    const aIndexFirst = await fetchNotesIndex();
    const aIndexSecond = await fetchNotesIndex();
    const aNote = await fetchNoteById('cn-t5-l02');
    expect(aIndexFirst).toHaveLength(1);
    expect(aIndexFirst[0].note_id).toBe('cn-t5-l02');
    expect(aIndexSecond).toEqual(aIndexFirst);
    expect(aNote.topic_title).toBe('Secret Term 5 Note for A');
    expect(getSpy).toHaveBeenCalledTimes(2); // 1 index + 1 note (second index served from A's cache)

    // Switch directly to User B: A's cached catalogue & Term 5 note must NOT be served
    await act(async () => {
      screen.getByText('Login B').click();
    });
    expect(screen.getByTestId('active-user').textContent).toBe('user-b');

    const bIndex = await fetchNotesIndex();
    expect(bIndex[0].note_id).toBe('cn-t1-l01');
    await expect(fetchNoteById('cn-t5-l02')).rejects.toThrow('TERM_LOCKED');
    expect(getSpy).toHaveBeenCalledTimes(4);
  });

  it('prevents an in-flight fetch from repopulating the cache after logout', async () => {
    vi.spyOn(api, 'post').mockImplementation(async (url: string) => {
      if (url === '/api/auth/refresh') throw new Error('unauthenticated');
      if (url === '/api/auth/google') return { user: userA, csrf_token: 'csrf-a' };
      return {};
    });

    const slowNote = deferred<any>();
    let fetchCount = 0;
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/api/notes/cn-t5-l02') {
        fetchCount += 1;
        if (fetchCount === 1) return slowNote.promise;
        return { note_id: 'cn-t5-l02', topic_title: 'Fresh Fetch', term: 'Term 5', subject_code: 'CN' };
      }
      return [];
    });

    render(
      <AuthProvider>
        <AuthCacheProbe />
      </AuthProvider>
    );

    await waitFor(() => expect(screen.getByTestId('active-user').textContent).toBe('anon'));
    await act(async () => {
      screen.getByText('Login A').click();
    });
    expect(screen.getByTestId('active-user').textContent).toBe('user-a');

    // Start in-flight note request while logged in as A
    const inflightPromise = fetchNoteById('cn-t5-l02');

    // Logout before slowNote resolves
    await act(async () => {
      screen.getByText('Logout').click();
    });
    expect(screen.getByTestId('active-user').textContent).toBe('anon');

    // Resolve stale in-flight request after logout
    await act(async () => {
      slowNote.resolve({
        note_id: 'cn-t5-l02',
        topic_title: 'Stale In-Flight Payload',
        term: 'Term 5',
        subject_code: 'CN',
      });
      await inflightPromise;
    });

    // Log back in as User A -> cache must NOT return 'Stale In-Flight Payload'
    await act(async () => {
      screen.getByText('Login A').click();
    });
    const fresh = await fetchNoteById('cn-t5-l02');
    expect(fresh.topic_title).toBe('Fresh Fetch');
    expect(fetchCount).toBe(2);
  });
});
