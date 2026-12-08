import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  __resetApiClientAuthStateForTests,
  getCsrfToken,
  publishAuthSync,
  refreshAuthSession,
  setCsrfToken,
  subscribeAuthSync,
} from '../services/apiClient';
import type { User } from '../types/note';

const makeUser = (overrides: Partial<User> = {}): User => ({
  user_id: 'u-1',
  email: 'student.25bcs101@sst.scaler.com',
  display_name: 'Student One',
  username: 'student1',
  active_term: 6,
  status: 'active',
  max_allowed_term: 16,
  ...overrides,
});

describe('Cross-tab and concurrent auth refresh coordination', () => {
  beforeEach(() => {
    __resetApiClientAuthStateForTests();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    __resetApiClientAuthStateForTests();
    sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it('deduplicates simultaneous in-tab refreshAuthSession calls into a single fetch', async () => {
    let resolveFetch!: (value: Response) => void;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        })
    );
    vi.stubGlobal('fetch', fetchMock);

    const p1 = refreshAuthSession();
    const p2 = refreshAuthSession();
    const p3 = refreshAuthSession();

    expect(fetchMock).toHaveBeenCalledTimes(1);

    resolveFetch(
      new Response(JSON.stringify({ user: makeUser(), csrf_token: 'csrf-1' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    const [r1, r2, r3] = await Promise.all([p1, p2, p3]);
    expect(r1).toMatchObject({ status: 'ok', csrf_token: 'csrf-1' });
    expect(r2).toMatchObject({ status: 'ok', csrf_token: 'csrf-1' });
    expect(r3).toMatchObject({ status: 'ok', csrf_token: 'csrf-1' });
    expect(getCsrfToken()).toBe('csrf-1');
  });

  it('rejects stale out-of-order refresh responses when auth state was updated concurrently', async () => {
    let resolveSlowRefresh!: (value: Response) => void;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveSlowRefresh = resolve;
        })
    );
    vi.stubGlobal('fetch', fetchMock);

    const stalePromise = refreshAuthSession();

    // Newer login/refresh completes in another tab / channel before slow request resolves
    const newerUser = makeUser({ user_id: 'u-newer', display_name: 'Newer User' });
    publishAuthSync({ type: 'refreshed', user: newerUser, csrfToken: 'csrf-newer' });

    // Stale in-flight refresh finally resolves with old user & token
    resolveSlowRefresh(
      new Response(
        JSON.stringify({ user: makeUser({ user_id: 'u-old' }), csrf_token: 'csrf-stale' }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    const res = await stalePromise;
    expect(res).toMatchObject({ status: 'ok', csrf_token: 'csrf-newer' });
    expect(getCsrfToken()).toBe('csrf-newer');
  });

  it('reuses recent cross-tab BroadcastChannel refresh under Web Locks without redundant POST', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);

    const lockSpy = vi.fn(async (_name: string, cb: () => Promise<unknown>) => cb());
    vi.stubGlobal('navigator', { ...navigator, locks: { request: lockSpy } });

    const syncedEvents: string[] = [];
    const unsub = subscribeAuthSync((evt) => syncedEvents.push(evt.type));

    // Tab 1 broadcasts its fresh refresh
    publishAuthSync({ type: 'refreshed', user: makeUser(), csrfToken: 'csrf-from-tab1' });

    // Tab 2 acquires Web Lock and sees recent refresh
    const tab2Result = await refreshAuthSession();
    unsub();

    expect(lockSpy).toHaveBeenCalledWith('sst-auth-refresh', expect.any(Function));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(tab2Result).toMatchObject({ status: 'ok', csrf_token: 'csrf-from-tab1' });
    expect(syncedEvents).toContain('refreshed');
  });

  it('clears CSRF token and broadcasts logout when refresh returns 401 expired/reused', async () => {
    setCsrfToken('csrf-existing');
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Refresh session expired' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    vi.stubGlobal('fetch', fetchMock);

    const events: string[] = [];
    const unsub = subscribeAuthSync((evt) => events.push(evt.type));

    const res = await refreshAuthSession({ force: true });
    unsub();

    expect(res.status).toBe('unauthenticated');
    expect(getCsrfToken()).toBeNull();
    expect(events).toContain('logged-out');
  });

  it('preserves existing session and CSRF token on transient network failure', async () => {
    setCsrfToken('csrf-keep');
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    const events: string[] = [];
    const unsub = subscribeAuthSync((evt) => events.push(evt.type));

    const res = await refreshAuthSession({ force: true });
    unsub();

    expect(res.status).toBe('network_error');
    expect(getCsrfToken()).toBe('csrf-keep');
    expect(events).not.toContain('logged-out');
  });
});
