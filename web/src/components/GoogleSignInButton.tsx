import React, { useEffect, useRef, useState, useId } from 'react';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/apiClient';

declare global {
  interface Window {
    google?: any;
  }
}

interface GoogleSignInButtonProps {
  theme?: 'outline' | 'filled_blue' | 'filled_black';
  size?: 'large' | 'medium' | 'small';
}

const NONCE_MAX_AGE_MS = 4 * 60 * 1000; // Refresh proactively before 5-min backend TTL

// Module-level singleton state coordinating GIS initialization and single-use OAuth nonces
let activeNonce: string | null = null;
let activeNonceIssuedAt = 0;
let initializedNonce: string | null = null;
let pendingNoncePromise: Promise<string> | null = null;
let globalAuthHandler: ((credential: string, nonce?: string) => Promise<void>) | null = null;
let globalErrorHandler: ((err: string) => void) | null = null;

export function _resetGoogleSignInStateForTest() {
  activeNonce = null;
  activeNonceIssuedAt = 0;
  initializedNonce = null;
  pendingNoncePromise = null;
  globalAuthHandler = null;
  globalErrorHandler = null;
}

async function ensureFreshNonce(forceRefresh = false): Promise<string> {
  const isFresh = Boolean(activeNonce) && Date.now() - activeNonceIssuedAt < NONCE_MAX_AGE_MS;
  if (!forceRefresh && isFresh && activeNonce) {
    return activeNonce;
  }
  if (pendingNoncePromise && !forceRefresh) {
    return pendingNoncePromise;
  }
  const fetchPromise = api
    .get<{ nonce: string }>('/api/auth/nonce')
    .then((res) => {
      const nonce = typeof res?.nonce === 'string' ? res.nonce.trim() : '';
      if (!nonce) {
        throw new Error('Authentication nonce was missing from server response.');
      }
      activeNonce = nonce;
      activeNonceIssuedAt = Date.now();
      return nonce;
    })
    .finally(() => {
      if (pendingNoncePromise === fetchPromise) {
        pendingNoncePromise = null;
      }
    });
  pendingNoncePromise = fetchPromise;
  return fetchPromise;
}

function initializeGisClient(
  clientId: string,
  nonce: string,
  onRearm?: (freshNonce: string) => void
): void {
  if (!window.google?.accounts?.id || initializedNonce === nonce) {
    return;
  }
  window.google.accounts.id.initialize({
    client_id: clientId,
    nonce,
    callback: async (response: any) => {
      if (response?.credential && globalAuthHandler) {
        const nonceToUse = activeNonce || nonce;
        activeNonce = null;
        activeNonceIssuedAt = 0;
        initializedNonce = null;
        try {
          if (globalErrorHandler) globalErrorHandler('');
          await globalAuthHandler(response.credential, nonceToUse);
        } catch (err: any) {
          const msg = err?.message || 'Google verification failed.';
          if (globalErrorHandler) globalErrorHandler(msg);
          ensureFreshNonce(true)
            .then((fresh) => {
              initializeGisClient(clientId, fresh, onRearm);
              onRearm?.(fresh);
            })
            .catch(() => {
              // Error surfaces on next manual trigger if server remains unreachable
            });
        }
      }
    },
    auto_select: false,
    context: 'signin'
  });
  initializedNonce = nonce;
}

export const GoogleSignInButton: React.FC<GoogleSignInButtonProps> = ({
  theme = 'outline',
  size = 'medium'
}) => {
  const { loginWithGoogle } = useAuth();
  const buttonRef = useRef<HTMLDivElement>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isRendered, setIsRendered] = useState<boolean>(false);
  const containerId = useId();
  const clientId = (import.meta.env.VITE_GOOGLE_CLIENT_ID || '').trim();

  useEffect(() => {
    // Keep active handler pointed to current instance
    globalAuthHandler = loginWithGoogle;
    globalErrorHandler = (msg: string) => setErrorMessage(msg || null);
  }, [loginWithGoogle]);

  useEffect(() => {
    if (!clientId) return;

    let checkInterval: ReturnType<typeof setInterval> | null = null;
    let refreshInterval: ReturnType<typeof setInterval> | null = null;
    let isCancelled = false;

    const renderButtonIntoContainer = () => {
      if (isCancelled || !window.google?.accounts?.id || !buttonRef.current) {
        return false;
      }
      // Dedicated container with no React children prevents removeChild DOM conflicts
      buttonRef.current.innerHTML = '';
      window.google.accounts.id.renderButton(buttonRef.current, {
        theme,
        size,
        shape: 'rectangular',
        text: 'signin_with',
        logo_alignment: 'left'
      });
      if (!isCancelled) {
        setIsRendered(true);
      }
      return true;
    };

    const initializeGisWithNonce = (nonce: string): boolean => {
      if (isCancelled || !window.google?.accounts?.id || !buttonRef.current) {
        return false;
      }
      try {
        initializeGisClient(clientId, nonce, () => {
          renderButtonIntoContainer();
        });
        return renderButtonIntoContainer();
      } catch (e) {
        console.error('[GoogleAuth] Error rendering button:', e);
        return false;
      }
    };

    const setupGoogleButton = async () => {
      try {
        const nonce = await ensureFreshNonce();
        if (isCancelled) return false;
        return initializeGisWithNonce(nonce);
      } catch (err: any) {
        if (!isCancelled) {
          setErrorMessage(err?.message || 'Unable to initialize secure sign-in session.');
        }
        return false;
      }
    };

    void setupGoogleButton().then((ready) => {
      if (ready || isCancelled) return;
      checkInterval = setInterval(() => {
        if (window.google?.accounts?.id && buttonRef.current) {
          void setupGoogleButton().then((done) => {
            if (done && checkInterval) {
              clearInterval(checkInterval);
              checkInterval = null;
            }
          });
        }
      }, 200);
    });

    // Periodically rotate nonce before the backend TTL expires if user stays on /login
    refreshInterval = setInterval(() => {
      void ensureFreshNonce(true)
        .then((fresh) => {
          initializeGisWithNonce(fresh);
        })
        .catch(() => {});
    }, NONCE_MAX_AGE_MS);

    const timeout = setTimeout(() => {
      if (checkInterval) {
        clearInterval(checkInterval);
        checkInterval = null;
      }
    }, 6000);

    return () => {
      isCancelled = true;
      if (checkInterval) clearInterval(checkInterval);
      if (refreshInterval) clearInterval(refreshInterval);
      clearTimeout(timeout);
    };
  }, [clientId, theme, size]);

  const handleManualTrigger = async () => {
    if (!clientId) {
      setErrorMessage('Google Sign-In is not configured (missing VITE_GOOGLE_CLIENT_ID).');
      return;
    }
    if (!window.google?.accounts?.id) {
      setErrorMessage(
        'Google Services loading. Please check if an ad-blocker or shields is blocking accounts.google.com.'
      );
      return;
    }
    try {
      const nonce = await ensureFreshNonce();
      initializeGisClient(clientId, nonce);
      window.google.accounts.id.prompt();
    } catch (err: any) {
      setErrorMessage(err?.message || 'Unable to prepare Google sign-in.');
    }
  };

  return (
    <div
      data-container-id={containerId}
      style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center' }}
    >
      {/* 
        Dedicated empty DOM container strictly for Google GIS to mount iframe.
        React renders NO children into this div to guarantee zero DOM collisions.
      */}
      <div
        ref={buttonRef}
        style={{
          display: isRendered ? 'flex' : 'none',
          minHeight: size === 'large' ? '40px' : '36px',
          alignItems: 'center'
        }}
      />

      {/* 
        React fallback button rendered as a sibling outside buttonRef while GIS is loading
      */}
      {!isRendered && (
        <button
          type="button"
          onClick={handleManualTrigger}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.65rem',
            background: '#ffffff',
            color: '#3c4043',
            border: '1px solid #dadce0',
            borderRadius: '4px',
            padding: size === 'large' ? '0.55rem 1.15rem' : '0.4rem 0.85rem',
            fontSize: size === 'large' ? '0.92rem' : '0.85rem',
            fontWeight: 500,
            cursor: 'pointer',
            boxShadow: '0 1px 2px rgba(0,0,0,0.1)',
            fontFamily: 'Roboto, sans-serif'
          }}
        >
          <svg width="18" height="18" viewBox="0 0 48 48">
            <path
              fill="#EA4335"
              d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
            />
            <path
              fill="#4285F4"
              d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
            />
            <path
              fill="#FBBC05"
              d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.28-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
            />
            <path
              fill="#34A853"
              d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
            />
          </svg>
          <span>Sign in with Google</span>
        </button>
      )}

      {errorMessage && (
        <span
          style={{
            fontSize: '0.75rem',
            color: 'var(--accent-rose)',
            marginTop: '0.35rem',
            textAlign: 'center',
            maxWidth: '240px'
          }}
        >
          {errorMessage}
        </span>
      )}
    </div>
  );
};
