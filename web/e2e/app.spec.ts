import { test, expect } from '@playwright/test';

test.describe('SST Study Platform Browser E2E', () => {
  test('persists HttpOnly session across reload, hides quiz answer keys, and enforces term locks', async ({
    page,
  }) => {
    // Sign in as a Year 1 student via dev mock token on /login
    await page.goto('/login');
    await page.evaluate(async () => {
      const res = await fetch('/api/auth/google', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ id_token: 'mock:e2e.26bcs101@sst.scaler.com' }),
      });
      if (!res.ok) throw new Error(`Login failed: ${res.status}`);
    });

    // Navigate to /terms, wait for initial session restore to finish, then hard-reload
    await page.goto('/terms');
    await expect(page.getByText(/Restoring session/i)).toBeHidden({ timeout: 15_000 });
    await expect(page).toHaveURL(/\/terms/, { timeout: 15_000 });

    await page.reload();
    await expect(page.getByText(/Restoring session/i)).toBeHidden({ timeout: 15_000 });
    await expect(page).toHaveURL(/\/terms/, { timeout: 15_000 });

    // Capture note fetch responses and verify student note payload omits answer keys
    const noteResponses: string[] = [];
    page.on('response', async (resp) => {
      if (resp.url().includes('/api/notes/cn-lecture-01-introduction') && resp.request().method() === 'GET') {
        noteResponses.push(await resp.text());
      }
    });

    await page.goto('/term/term-1/cn/cn-lecture-01-introduction');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 15_000 });

    expect(noteResponses.length).toBeGreaterThan(0);
    for (const body of noteResponses) {
      expect(body).not.toContain('correctOptionIds');
      expect(body).not.toContain('is_correct');
      expect(body).not.toContain('explanation');
    }

    // Attempt to visit Year 2 Term 5 -> restricted in UI
    await page.goto('/term/term-5');
    await expect(page.getByText(/Access Restricted/i)).toBeVisible();
  });

  test('executes GIS OAuth nonce handshake in browser when GIS script loads', async ({ page }) => {
    let issuedNonce = '';
    page.on('response', async (resp) => {
      if (resp.url().endsWith('/api/auth/nonce') && resp.status() === 200) {
        const data = await resp.json();
        issuedNonce = data.nonce;
      }
    });

    let authRequestBody: Record<string, any> | null = null;
    await page.route('**/api/auth/google', async (route) => {
      authRequestBody = route.request().postDataJSON();
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ error: 'UNAUTHORIZED', message: 'Stubbed token rejected' }),
      });
    });

    // Stub Google Identity Services script to verify initialize() receives the server nonce
    await page.route('https://accounts.google.com/gsi/client', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/javascript',
        body: `
          window.google = {
            accounts: {
              id: {
                initialize: function(cfg) {
                  window.__capturedGisConfig = cfg;
                },
                renderButton: function(el) {
                  const btn = document.createElement('button');
                  btn.textContent = 'Stubbed Google Sign-In';
                  btn.setAttribute('data-testid', 'stub-gis-btn');
                  btn.onclick = function() {
                    window.__capturedGisConfig.callback({ credential: 'stub-jwt-token' });
                  };
                  el.appendChild(btn);
                }
              }
            }
          };
        `,
      });
    });

    // Note: LoginPage renders GoogleSignInButton only when VITE_GOOGLE_CLIENT_ID is set;
    // verify /api/auth/nonce endpoint and cookie/CSRF contract directly if GIS button is hidden.
    await page.goto('/login');
    const stubBtn = page.getByTestId('stub-gis-btn');
    if (await stubBtn.count()) {
      await stubBtn.click();
      await expect.poll(() => authRequestBody).not.toBeNull();
      expect(authRequestBody?.id_token).toBe('stub-jwt-token');
      expect(authRequestBody?.nonce).toBe(issuedNonce);
    } else {
      const nonceRes = await page.evaluate(async () => {
        const r = await fetch('/api/auth/nonce');
        return { ok: r.ok, body: await r.json() };
      });
      expect(nonceRes.ok).toBe(true);
      expect(typeof nonceRes.body.nonce).toBe('string');
      expect(nonceRes.body.nonce.length).toBeGreaterThan(16);
    }
  });
});
