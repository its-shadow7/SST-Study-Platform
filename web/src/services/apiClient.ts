import type { User } from '../types/note';

function safeStorageGet(storage: Storage | undefined, key: string): string | null {
  if (!storage) return null;
  try {
    return storage.getItem(key);
  } catch {
    return null;
  }
}

function safeStorageSet(storage: Storage | undefined, key: string, value: string): void {
  if (!storage) return;
  try {
    storage.setItem(key, value);
  } catch {
    // Ignore storage quota/privacy-mode errors
  }
}

function safeStorageRemove(storage: Storage | undefined, key: string): void {
  if (!storage) return;
  try {
    storage.removeItem(key);
  } catch {
    // Ignore storage privacy-mode errors
  }
}

let currentCsrfToken: string | null =
  typeof window !== 'undefined' ? safeStorageGet(window.sessionStorage, 'sst_csrf_token') : null;

export function setCsrfToken(token: string | null) {
  currentCsrfToken = token;
  if (typeof window !== 'undefined') {
    if (token) {
      safeStorageSet(window.sessionStorage, 'sst_csrf_token', token);
    } else {
      safeStorageRemove(window.sessionStorage, 'sst_csrf_token');
    }
  }
}

export function getCsrfToken(): string | null {
  if (!currentCsrfToken && typeof window !== 'undefined') {
    currentCsrfToken = safeStorageGet(window.sessionStorage, 'sst_csrf_token');
  }
  return currentCsrfToken;
}

export interface ApiError {
  error: string;
  message: string;
  request_id?: string;
  status: number;
}

export type RefreshSessionResult =
  | { status: 'ok'; user: User; csrf_token: string }
  | { status: 'unauthenticated' }
  | { status: 'network_error' };

type AuthSyncEvent =
  | { type: 'refreshed'; user: User; csrfToken: string; ts: number }
  | { type: 'logged-out'; ts: number };

const AUTH_CHANNEL_NAME = 'sst-auth-sync';
const AUTH_LOCK_NAME = 'sst-auth-refresh';
const SHARED_REFRESH_STORAGE_KEY = 'sst_auth_last_refresh';
const RECENT_REFRESH_WINDOW_MS = 3000;

let authEpoch = 0;
let lastRefreshedState: { user: User; csrfToken: string; ts: number } | null = null;
let refreshPromise: Promise<RefreshSessionResult> | null = null;
let refreshIsForced = false;
let sharedRefreshCleanupTimer: ReturnType<typeof setTimeout> | null = null;
const authSyncListeners = new Set<(event: AuthSyncEvent) => void>();
let broadcastChannel: BroadcastChannel | null = null;

export function getAuthEpoch(): number {
  return authEpoch;
}

function scrubLegacySharedRefreshStorage(): void {
  if (typeof window === 'undefined') return;
  safeStorageRemove(window.localStorage, SHARED_REFRESH_STORAGE_KEY);
}

function readSharedRefreshState(): { user: User; csrfToken: string; ts: number } | null {
  const now = Date.now();
  if (lastRefreshedState && now - lastRefreshedState.ts > RECENT_REFRESH_WINDOW_MS) {
    lastRefreshedState = null;
  }
  // Never read or persist auth user PII / CSRF tokens from localStorage;
  // coordinate live tabs in memory via BroadcastChannel + Web Locks only.
  return lastRefreshedState;
}

function writeSharedRefreshState(state: { user: User; csrfToken: string; ts: number } | null): void {
  if (sharedRefreshCleanupTimer !== null) {
    clearTimeout(sharedRefreshCleanupTimer);
    sharedRefreshCleanupTimer = null;
  }
  scrubLegacySharedRefreshStorage();
  if (state) {
    sharedRefreshCleanupTimer = setTimeout(() => {
      sharedRefreshCleanupTimer = null;
      if (lastRefreshedState && Date.now() - lastRefreshedState.ts >= RECENT_REFRESH_WINDOW_MS) {
        lastRefreshedState = null;
      }
      scrubLegacySharedRefreshStorage();
    }, RECENT_REFRESH_WINDOW_MS + 50);
  }
}

function notifyAuthSyncListeners(event: AuthSyncEvent): void {
  authSyncListeners.forEach((listener) => {
    try {
      listener(event);
    } catch {
      // Isolate failing listener from sibling subscribers
    }
  });
}

function ensureBroadcastChannel(): BroadcastChannel | null {
  if (broadcastChannel || typeof BroadcastChannel === 'undefined') {
    return broadcastChannel;
  }
  try {
    broadcastChannel = new BroadcastChannel(AUTH_CHANNEL_NAME);
    broadcastChannel.onmessage = (msg: MessageEvent<AuthSyncEvent>) => {
      const payload = msg?.data;
      if (!payload || typeof payload !== 'object') return;
      if (payload.type === 'refreshed' && payload.user && payload.csrfToken) {
        authEpoch += 1;
        setCsrfToken(payload.csrfToken);
        lastRefreshedState = {
          user: payload.user,
          csrfToken: payload.csrfToken,
          ts: typeof payload.ts === 'number' ? payload.ts : Date.now(),
        };
        notifyAuthSyncListeners(payload);
      } else if (payload.type === 'logged-out') {
        authEpoch += 1;
        setCsrfToken(null);
        lastRefreshedState = null;
        notifyAuthSyncListeners(payload);
      }
    };
  } catch {
    broadcastChannel = null;
  }
  return broadcastChannel;
}

if (typeof window !== 'undefined') {
  scrubLegacySharedRefreshStorage();
  ensureBroadcastChannel();
}

export function subscribeAuthSync(listener: (event: AuthSyncEvent) => void): () => void {
  ensureBroadcastChannel();
  authSyncListeners.add(listener);
  return () => {
    authSyncListeners.delete(listener);
    if (authSyncListeners.size === 0 && broadcastChannel) {
      try {
        broadcastChannel.close();
      } catch {
        // Ignore close errors
      }
      broadcastChannel = null;
    }
  };
}

export function publishAuthSync(
  event:
    | { type: 'refreshed'; user: User; csrfToken: string }
    | { type: 'logged-out' }
): void {
  authEpoch += 1;
  const ts = Date.now();
  const fullEvent: AuthSyncEvent =
    event.type === 'refreshed'
      ? { type: 'refreshed', user: event.user, csrfToken: event.csrfToken, ts }
      : { type: 'logged-out', ts };

  if (fullEvent.type === 'refreshed') {
    setCsrfToken(fullEvent.csrfToken);
    const snapshot = {
      user: fullEvent.user,
      csrfToken: fullEvent.csrfToken,
      ts,
    };
    lastRefreshedState = snapshot;
    writeSharedRefreshState(snapshot);
  } else {
    setCsrfToken(null);
    lastRefreshedState = null;
    writeSharedRefreshState(null);
  }

  try {
    ensureBroadcastChannel()?.postMessage(fullEvent);
  } catch {
    // Best-effort cross-tab sync
  }
  notifyAuthSyncListeners(fullEvent);
}

export function __resetApiClientAuthStateForTests(): void {
  authEpoch = 0;
  lastRefreshedState = null;
  refreshPromise = null;
  refreshIsForced = false;
  authSyncListeners.clear();
  writeSharedRefreshState(null);
  if (typeof window !== 'undefined') {
    safeStorageRemove(window.sessionStorage, 'sst_csrf_token');
  }
  currentCsrfToken = null;
  if (broadcastChannel) {
    try {
      broadcastChannel.close();
    } catch {
      // Ignore close errors in test teardown
    }
    broadcastChannel = null;
  }
}

async function withCrossTabLock<T>(fn: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== 'undefined' ? (navigator as any).locks : undefined;
  if (locks && typeof locks.request === 'function') {
    let lockEntered = false;
    try {
      return await locks.request(AUTH_LOCK_NAME, () => {
        lockEntered = true;
        return fn();
      });
    } catch (err) {
      // Fall back to direct execution only if Web Locks itself threw before entering fn()
      if (!lockEntered) {
        return fn();
      }
      throw err;
    }
  }
  return fn();
}

/**
 * Deduplicated, cross-tab coordinated auth session refresh.
 * Calls /api/auth/refresh under Web Locks (when available), shares short-lived
 * state strictly in memory via BroadcastChannel (never localStorage), protects
 * against out-of-order responses, and avoids false logouts on transient network/5xx errors.
 */
export async function refreshAuthSession(
  options: { force?: boolean } = {}
): Promise<RefreshSessionResult> {
  const force = Boolean(options.force);
  const requestStartedAt = Date.now();
  while (refreshPromise) {
    if (!force || refreshIsForced) {
      return refreshPromise;
    }
    // Wait for any in-flight unforced refresh to settle, then re-check before starting a forced one.
    const settled = await refreshPromise.catch(() => undefined);
    if (settled?.status === 'ok' && lastRefreshedState && lastRefreshedState.ts >= requestStartedAt) {
      return settled;
    }
  }

  refreshIsForced = force;
  const run = withCrossTabLock(async (): Promise<RefreshSessionResult> => {
    const startEpoch = authEpoch;
    // If another tab just completed a refresh while we waited for the lock, reuse it synchronously.
    if (!force) {
      const recent = readSharedRefreshState();
      if (recent && Date.now() - recent.ts <= RECENT_REFRESH_WINDOW_MS) {
        if (recent.csrfToken && getCsrfToken() !== recent.csrfToken) {
          setCsrfToken(recent.csrfToken);
        }
        return {
          status: 'ok' as const,
          user: recent.user,
          csrf_token: recent.csrfToken,
        };
      }
    }

    try {
      const response = await fetch('/api/auth/refresh', {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
        },
      });

      if (response.status === 401 || response.status === 403) {
        if (authEpoch !== startEpoch) {
          const newer = readSharedRefreshState();
          if (newer) {
            return {
              status: 'ok' as const,
              user: newer.user,
              csrf_token: newer.csrfToken,
            };
          }
        } else {
          publishAuthSync({ type: 'logged-out' });
        }
        return { status: 'unauthenticated' as const };
      }

      if (!response.ok) {
        return { status: 'network_error' as const };
      }

      const data = await response.json();
      // Ignore stale responses if a newer login/logout already updated authEpoch
      if (authEpoch !== startEpoch) {
        const newer = readSharedRefreshState();
        if (newer) {
          return {
            status: 'ok' as const,
            user: newer.user,
            csrf_token: newer.csrfToken,
          };
        }
        return { status: 'unauthenticated' as const };
      }

      if (data?.user && data?.csrf_token) {
        publishAuthSync({
          type: 'refreshed',
          user: data.user as User,
          csrfToken: data.csrf_token as string,
        });
        return {
          status: 'ok' as const,
          user: data.user as User,
          csrf_token: data.csrf_token as string,
        };
      }
      return { status: 'unauthenticated' as const };
    } catch {
      return { status: 'network_error' as const };
    }
  }).finally(() => {
    refreshPromise = null;
    refreshIsForced = false;
  });

  refreshPromise = run;
  return run;
}

async function request<T>(
  endpoint: string,
  options: RequestInit = {},
  isRetry = false
): Promise<T> {
  const headers = new Headers(options.headers || {});

  if (!headers.has('Content-Type') && options.body && typeof options.body === 'string') {
    headers.set('Content-Type', 'application/json');
  }

  // Include session-bound CSRF token on state-changing requests
  const method = (options.method || 'GET').toUpperCase();
  const token = getCsrfToken();
  if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method) && token) {
    headers.set('x-csrf-token', token);
  }

  const response = await fetch(endpoint, {
    ...options,
    headers,
    credentials: 'include', // Send and receive HttpOnly cookies
  });

  if (response.status === 204) {
    return {} as T;
  }

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    const errorMsg = String(data.message || data.detail || '');
    const isCsrfError =
      response.status === 403 &&
      (errorMsg.toLowerCase().includes('csrf') || errorMsg.toLowerCase().includes('unrecognised'));
    const isAuthError = response.status === 401 && !endpoint.includes('/api/auth/');

    // Force a real refresh on rejected CSRF/access token before retrying once
    if (!isRetry && (isCsrfError || isAuthError) && !endpoint.includes('/api/auth/refresh')) {
      const refreshResult = await refreshAuthSession({ force: true });
      if (refreshResult.status === 'ok') {
        const newCsrf = refreshResult.csrf_token;
        const retryHeaders = new Headers(options.headers || {});
        if (!retryHeaders.has('Content-Type') && options.body && typeof options.body === 'string') {
          retryHeaders.set('Content-Type', 'application/json');
        }
        if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method)) {
          retryHeaders.set('x-csrf-token', newCsrf);
        }
        return request<T>(endpoint, { ...options, headers: retryHeaders }, true);
      }
    }

    const error: ApiError = {
      status: response.status,
      error: data.error || 'API_ERROR',
      message: errorMsg || `Request failed with status ${response.status}`,
      request_id: data.request_id,
    };
    throw error;
  }

  return data as T;
}

export const api = {
  get: <T>(url: string, options?: RequestInit) => request<T>(url, { ...options, method: 'GET' }),
  post: <T>(url: string, body?: any, options?: RequestInit) =>
    request<T>(url, { ...options, method: 'POST', body: body ? JSON.stringify(body) : undefined }),
  put: <T>(url: string, body?: any, options?: RequestInit) =>
    request<T>(url, { ...options, method: 'PUT', body: body ? JSON.stringify(body) : undefined }),
  patch: <T>(url: string, body?: any, options?: RequestInit) =>
    request<T>(url, { ...options, method: 'PATCH', body: body ? JSON.stringify(body) : undefined }),
  delete: <T>(url: string, options?: RequestInit) =>
    request<T>(url, { ...options, method: 'DELETE' }),
};
