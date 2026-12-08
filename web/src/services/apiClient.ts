import type { User } from '../types/note';

let currentCsrfToken: string | null =
  typeof window !== 'undefined' ? sessionStorage.getItem('sst_csrf_token') : null;

export function setCsrfToken(token: string | null) {
  currentCsrfToken = token;
  if (typeof window !== 'undefined') {
    if (token) {
      sessionStorage.setItem('sst_csrf_token', token);
    } else {
      sessionStorage.removeItem('sst_csrf_token');
    }
  }
}

export function getCsrfToken(): string | null {
  if (!currentCsrfToken && typeof window !== 'undefined') {
    currentCsrfToken = sessionStorage.getItem('sst_csrf_token');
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
const RECENT_REFRESH_WINDOW_MS = 3000;

let authEpoch = 0;
let lastRefreshedState: { user: User; csrfToken: string; ts: number } | null = null;
let refreshPromise: Promise<RefreshSessionResult> | null = null;
const authSyncListeners = new Set<(event: AuthSyncEvent) => void>();
let broadcastChannel: BroadcastChannel | null = null;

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
        authSyncListeners.forEach((listener) => listener(payload));
      } else if (payload.type === 'logged-out') {
        authEpoch += 1;
        setCsrfToken(null);
        lastRefreshedState = null;
        authSyncListeners.forEach((listener) => listener(payload));
      }
    };
  } catch {
    broadcastChannel = null;
  }
  return broadcastChannel;
}

if (typeof window !== 'undefined') {
  ensureBroadcastChannel();
}

export function subscribeAuthSync(listener: (event: AuthSyncEvent) => void): () => void {
  ensureBroadcastChannel();
  authSyncListeners.add(listener);
  return () => {
    authSyncListeners.delete(listener);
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
    lastRefreshedState = {
      user: fullEvent.user,
      csrfToken: fullEvent.csrfToken,
      ts,
    };
  } else {
    setCsrfToken(null);
    lastRefreshedState = null;
  }

  try {
    ensureBroadcastChannel()?.postMessage(fullEvent);
  } catch {
    // Best-effort cross-tab sync
  }
  authSyncListeners.forEach((listener) => listener(fullEvent));
}

export function __resetApiClientAuthStateForTests(): void {
  authEpoch = 0;
  lastRefreshedState = null;
  refreshPromise = null;
  authSyncListeners.clear();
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
    return locks.request(AUTH_LOCK_NAME, () => fn());
  }
  return fn();
}

/**
 * Deduplicated, cross-tab coordinated auth session refresh.
 * Calls /api/auth/refresh under Web Locks (when available), shares results via
 * BroadcastChannel, protects against out-of-order responses, and avoids false
 * logouts on transient network/5xx errors.
 */
export async function refreshAuthSession(
  options: { force?: boolean } = {}
): Promise<RefreshSessionResult> {
  if (refreshPromise) {
    return refreshPromise;
  }

  refreshPromise = withCrossTabLock(async () => {
    // If another tab just refreshed within RECENT_REFRESH_WINDOW_MS, reuse it
    if (
      !options.force &&
      lastRefreshedState &&
      Date.now() - lastRefreshedState.ts <= RECENT_REFRESH_WINDOW_MS &&
      getCsrfToken() === lastRefreshedState.csrfToken
    ) {
      return {
        status: 'ok' as const,
        user: lastRefreshedState.user,
        csrf_token: lastRefreshedState.csrfToken,
      };
    }

    const startEpoch = authEpoch;
    try {
      const response = await fetch('/api/auth/refresh', {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
        },
      });

      if (response.status === 401 || response.status === 403) {
        if (authEpoch === startEpoch) {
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
        if (lastRefreshedState) {
          return {
            status: 'ok' as const,
            user: lastRefreshedState.user,
            csrf_token: lastRefreshedState.csrfToken,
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
    } finally {
      refreshPromise = null;
    }
  });

  return refreshPromise;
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

    // Auto-refresh CSRF / session token and retry mutation once
    if (!isRetry && (isCsrfError || isAuthError) && !endpoint.includes('/api/auth/refresh')) {
      const refreshResult = await refreshAuthSession();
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
