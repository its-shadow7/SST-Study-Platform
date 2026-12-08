import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import { AuthProvider, useAuth } from '@/context/AuthContext';
import * as apiClient from '@/services/apiClient';
import type { ApiError } from '@/services/apiClient';

const ProfileProbe: React.FC<{ onResult: (msg: string) => void }> = ({ onResult }) => {
  const { user, loading, updateProfile } = useAuth();
  if (loading) return <div>loading</div>;
  return (
    <div>
      <span data-testid="user-name">{user?.display_name || 'none'}</span>
      <span data-testid="user-handle">{user?.username || 'none'}</span>
      <button
        type="button"
        onClick={async () => {
          try {
            await updateProfile({ username: 'mutated_handle', display_name: 'Fake Saved' });
            onResult('saved');
          } catch (err: any) {
            onResult(`error:${err?.message || 'failed'}`);
          }
        }}
      >
        Save Profile
      </button>
    </div>
  );
};

describe('AuthProvider updateProfile regression', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    apiClient.__resetApiClientAuthStateForTests();
    sessionStorage.clear();
  });

  const initialUser = {
    user_id: 'u-1',
    email: 'student.25bcs100@sst.scaler.com',
    display_name: 'Original Name',
    username: 'original_handle',
    active_term: 5,
    status: 'active',
    role: 'student' as const,
  };

  it('rejects on network failure and preserves previous authenticated user state', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: initialUser,
      csrf_token: 'csrf-1',
    });
    vi.spyOn(apiClient.api, 'patch').mockRejectedValueOnce(new TypeError('Failed to fetch'));
    const results: string[] = [];

    render(
      <AuthProvider>
        <ProfileProbe onResult={(m) => results.push(m)} />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('user-handle').textContent).toBe('original_handle');
    });

    await act(async () => {
      screen.getByRole('button', { name: 'Save Profile' }).click();
    });

    expect(results).toEqual(['error:Failed to fetch']);
    expect(screen.getByTestId('user-name').textContent).toBe('Original Name');
    expect(screen.getByTestId('user-handle').textContent).toBe('original_handle');
  });

  it('rejects on HTTP 500 server error and never claims success in dev mode', async () => {
    vi.spyOn(apiClient, 'refreshAuthSession').mockResolvedValueOnce({
      status: 'ok',
      user: initialUser,
      csrf_token: 'csrf-1',
    });
    const serverErr: ApiError = {
      error: 'SERVER_ERROR',
      message: 'Database unavailable',
      status: 500,
    };
    vi.spyOn(apiClient.api, 'patch').mockRejectedValueOnce(serverErr);
    const results: string[] = [];

    render(
      <AuthProvider>
        <ProfileProbe onResult={(m) => results.push(m)} />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('user-handle').textContent).toBe('original_handle');
    });

    await act(async () => {
      screen.getByRole('button', { name: 'Save Profile' }).click();
    });

    expect(results).toEqual(['error:Database unavailable']);
    expect(screen.getByTestId('user-name').textContent).toBe('Original Name');
    expect(screen.getByTestId('user-handle').textContent).toBe('original_handle');
  });
});
