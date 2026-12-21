import React, { createContext, useContext, useState, useEffect, useRef, ReactNode } from 'react';
import { User } from '../types/note';
import {
  api,
  getAuthEpoch,
  getCsrfToken,
  publishAuthSync,
  refreshAuthSession,
  setCsrfToken,
  subscribeAuthSync,
} from '../services/apiClient';
import { buildAuthCacheScope, setNotesCacheScope } from '../services/notesService';
import { clearUserProfileCache } from '../services/userService';
import { clearPrivateQueryCache } from '../app/providers/QueryProvider';

interface AuthContextType {
  user: User | null;
  loading: boolean;
  error: string | null;
  loginWithGoogle: (idToken: string, nonce?: string) => Promise<void>;
  loginDevMock: (email?: string) => Promise<void>;
  logout: () => Promise<void>;
  deleteAccount: () => Promise<void>;
  refreshSession: () => Promise<boolean>;
  updateProfile: (updates: {
    display_name?: string;
    username?: string;
    active_term?: number;
    avatar_url?: string | null;
    bio?: string | null;
    needs_profile_setup?: boolean;
  }) => Promise<User>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const hasInitializedAuth = useRef(false);
  const lastScopeRef = useRef<string | null>(null);

  const applyAuthenticatedUser = (nextUser: User | null) => {
    const scope = buildAuthCacheScope(nextUser);
    setNotesCacheScope(scope);
    if (lastScopeRef.current !== null && lastScopeRef.current !== scope) {
      clearPrivateQueryCache();
      clearUserProfileCache();
    }
    lastScopeRef.current = scope;
    setUser(nextUser);
  };

  const initAuth = async () => {
    setLoading(true);
    try {
      const result = await refreshAuthSession();
      if (result.status === 'ok') {
        applyAuthenticatedUser(result.user);
        setCsrfToken(result.csrf_token);
        setError(null);
      } else if (result.status === 'unauthenticated') {
        applyAuthenticatedUser(null);
        setCsrfToken(null);
      } else {
        setError('Unable to reach server to verify session.');
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const unsubscribe = subscribeAuthSync((evt) => {
      if (evt.type === 'refreshed') {
        applyAuthenticatedUser(evt.user);
        setError(null);
      } else if (evt.type === 'logged-out') {
        applyAuthenticatedUser(null);
      }
    });

    if (!hasInitializedAuth.current) {
      hasInitializedAuth.current = true;
      void initAuth();
    }

    return unsubscribe;
  }, []);

  const loginWithGoogle = async (idToken: string, nonce?: string) => {
    try {
      setLoading(true);
      setError(null);
      const payload: { id_token: string; nonce?: string } = { id_token: idToken };
      if (nonce) {
        payload.nonce = nonce;
      }
      const res = await api.post<{ user: User; csrf_token: string }>('/api/auth/google', payload);
      publishAuthSync({ type: 'refreshed', user: res.user, csrfToken: res.csrf_token });
    } catch (err: any) {
      setError(err.message || 'Google sign-in failed');
      throw err;
    } finally {
      setLoading(false);
    }
  };

  const loginDevMock = async (email: string = 'student@sst.scaler.com') => {
    try {
      setLoading(true);
      setError(null);
      const res = await api.post<{ user: User; csrf_token: string }>('/api/auth/google', { id_token: `mock:${email}` });
      publishAuthSync({ type: 'refreshed', user: res.user, csrfToken: res.csrf_token });
    } catch (err: any) {
      if (import.meta.env.DEV && (!err.status || err.status >= 500)) {
        console.warn('Backend server unavailable; activating local dev login bypass.');
        const isSpecial = email.toLowerCase().includes('admin') || !email.endsWith('@sst.scaler.com');
        const match = /(?:^|[._])([0-9]{2})[a-zA-Z]+[0-9]*@sst\.scaler\.com$/i.exec(email);
        const batch_year = match ? 2000 + parseInt(match[1], 10) : undefined;
        const now = new Date();
        const academic_year = now.getMonth() >= 6 ? now.getFullYear() : now.getFullYear() - 1;
        const year_of_study = isSpecial ? 4 : (batch_year ? Math.max(1, Math.min(academic_year - batch_year + 1, 4)) : 4);
        const max_allowed_term = 16;

        const mockUser: User = {
          user_id: 'mock_dev_student',
          email: email,
          display_name: email.split('@')[0].replace('.', ' ').replace(/^./, str => str.toUpperCase()),
          username: email.split('@')[0].replace(/[^a-zA-Z0-9_]/g, '_').toLowerCase(),
          active_term: 5,
          avatar_url: null,
          bio: 'Computer Science student at Scaler School of Technology',
          status: 'active',
          batch_year,
          year_of_study,
          max_allowed_term: 16,
          is_special: isSpecial
        };
        applyAuthenticatedUser(mockUser);
        setCsrfToken('mock_csrf_dev');
        setError(null);
        return;
      }
      setError(err.message || 'Dev mock sign-in failed');
      throw err;
    } finally {
      setLoading(false);
    }
  };

  const logout = async () => {
    try {
      if (!getCsrfToken()) {
        const restored = await refreshSession();
        if (!restored) return;
      }
      await api.post('/api/auth/logout');
    } catch (err) {
      console.warn('Logout error', err);
    } finally {
      publishAuthSync({ type: 'logged-out' });
    }
  };

  const deleteAccount = async () => {
    const prevUserId = user?.user_id;
    try {
      // See logout: make the account-deletion action resilient to a missing
      // session-scoped CSRF token without weakening the backend CSRF check.
      if (!getCsrfToken()) {
        const restored = await refreshSession();
        if (!restored) {
          throw new Error('Unable to verify active session before account deletion.');
        }
      }
      await api.delete('/api/users/me');
    } catch (err) {
      console.warn('Delete account error', err);
      // Do not clear local auth state after a failed deletion. Doing so makes the
      // UI look signed out while the server-side session is still active.
      throw err;
    }

    if (prevUserId) {
      try {
        window.localStorage.removeItem(`sst_recent_lectures_${prevUserId}`);
      } catch {
        // Ignore storage errors
      }
    }
    clearUserProfileCache();
    publishAuthSync({ type: 'logged-out' });
  };

  const refreshSession = async (): Promise<boolean> => {
    const result = await refreshAuthSession({ force: true });
    if (result.status === 'ok') {
      applyAuthenticatedUser(result.user);
      setCsrfToken(result.csrf_token);
      return true;
    }
    if (result.status === 'unauthenticated') {
      applyAuthenticatedUser(null);
      setCsrfToken(null);
    }
    return false;
  };

  const updateProfile = async (updates: {
    display_name?: string;
    username?: string;
    active_term?: number;
    avatar_url?: string | null;
    bio?: string | null;
    needs_profile_setup?: boolean;
  }): Promise<User> => {
    const startEpoch = getAuthEpoch();
    const updatedUser = await api.patch<User>('/api/users/me', updates);
    if (getAuthEpoch() !== startEpoch) {
      return updatedUser;
    }
    clearUserProfileCache(updatedUser.username);
    if (user?.username && user.username !== updatedUser.username) {
      clearUserProfileCache(user.username);
    }
    const csrf = getCsrfToken();
    if (csrf) {
      publishAuthSync({ type: 'refreshed', user: updatedUser, csrfToken: csrf });
    } else {
      applyAuthenticatedUser(updatedUser);
    }
    return updatedUser;
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        error,
        loginWithGoogle,
        loginDevMock,
        logout,
        deleteAccount,
        refreshSession,
        updateProfile
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
