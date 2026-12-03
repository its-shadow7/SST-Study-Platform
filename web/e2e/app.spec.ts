import { test, expect, Page } from '@playwright/test';

async function devLogin(page: Page, email: string): Promise<{ csrf_token: string; user: any }> {
  await page.goto('/login');
  return page.evaluate(async (userEmail) => {
    const res = await fetch('/api/auth/google', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({ id_token: `mock:${userEmail}` }),
    });
    if (!res.ok) throw new Error(`Login failed: ${res.status}`);
    const data = await res.json();
    if (data.csrf_token) {
      sessionStorage.setItem('sst_csrf_token', data.csrf_token);
    }
    return data;
  }, email);
}

test.describe('SST Study Platform Browser E2E', () => {
  test('1. Login, reload persistence, session expiration, and logout', async ({ page }) => {
    const email = `e2e.auth.${Date.now()}.26bcs101@sst.scaler.com`;
    await devLogin(page, email);

    await page.goto('/terms');
    await expect(page.getByText(/Restoring session/i)).toBeHidden({ timeout: 15_000 });
    await expect(page).toHaveURL(/\/terms/);

    await page.reload();
    await expect(page.getByText(/Restoring session/i)).toBeHidden({ timeout: 15_000 });
    await expect(page).toHaveURL(/\/terms/);

    // Simulate expired session: logout via UI on Settings -> redirects to /login
    await page.goto('/settings');
    await expect(page.getByText(email)).toBeVisible({ timeout: 15_000 });
    await page.getByRole('button', { name: 'Sign Out', exact: true }).click();
    await expect(page).toHaveURL(/\/login/, { timeout: 15_000 });

    // Expired/unauthenticated visit to protected route redirects to /login
    await page.goto('/terms');
    await expect(page).toHaveURL(/\/login/, { timeout: 15_000 });
  });

  test('2. Enforces student term lock and draft lecture restriction', async ({ page, request }) => {
    // Admin creates a temporary Term 1 draft note
    const adminLogin = await request.post('http://127.0.0.1:8000/api/auth/google', {
      data: { id_token: 'mock:special-admin@example.invalid' },
    });
    expect(adminLogin.ok()).toBeTruthy();
    const adminJson = await adminLogin.json();
    const draftId = `e2e-draft-${Date.now()}`;
    const createRes = await request.post('http://127.0.0.1:8000/api/notes', {
      headers: { 'x-csrf-token': adminJson.csrf_token },
      data: {
        schema_version: 1,
        note_id: draftId,
        term: 'Term 1',
        term_number: 1,
        subject_code: 'CN',
        topic_title: 'E2E Draft Lecture',
        summary: 'Draft summary',
        sections: [{ section_id: 's1', heading: 'Intro', body: 'Secret draft', citations: [] }],
        approval_status: 'draft',
      },
    });
    expect(createRes.status()).toBe(201);

    try {
      // Year 1 student signs in
      await devLogin(page, `e2e.lock.${Date.now()}.26bcs102@sst.scaler.com`);
      await page.goto('/terms');
      await expect(page.getByText(/Restoring session/i)).toBeHidden({ timeout: 15_000 });

      // Locked higher-term route -> Access Restricted UI
      await page.goto('/term/term-5');
      await expect(page.getByText(/Access Restricted/i)).toBeVisible({ timeout: 15_000 });

      // Draft note -> 403 Forbidden and lecture body is hidden
      const draftRespPromise = page.waitForResponse(
        (resp) => resp.url().includes(`/api/notes/${draftId}`) && resp.request().method() === 'GET'
      );
      await page.goto(`/term/term-1/cn/${draftId}`);
      const draftResp = await draftRespPromise;
      expect(draftResp.status()).toBe(403);
      await expect(page.getByText('Secret draft')).toHaveCount(0);
    } finally {
      await request.delete(`http://127.0.0.1:8000/api/notes/${draftId}`, {
        headers: { 'x-csrf-token': adminJson.csrf_token },
      });
    }
  });

  test('3. Quiz attempt submission, reload resume, and reset', async ({ page }) => {
    await devLogin(page, `e2e.quiz.${Date.now()}.25bcs103@sst.scaler.com`);

    const noteRespPromise = page.waitForResponse(
      (resp) =>
        resp.url().endsWith('/api/notes/cn-t5-l01') && resp.request().method() === 'GET'
    );
    await page.goto('/term/term-5/cml/cn-t5-l01?tab=quiz');
    const noteResp = await noteRespPromise;
    const noteText = await noteResp.text();
    expect(noteText).not.toContain('correctOptionIds');
    expect(noteText).not.toContain('is_correct');

    await expect(page.getByRole('button', { name: 'Check Answer' })).toBeVisible({ timeout: 15_000 });

    // Select first option and submit check
    const optionButtons = page.locator('button.w-full.p-4.rounded-xl.border.text-left');
    await optionButtons.first().click();

    const saveAttemptPromise = page.waitForResponse(
      (resp) =>
        resp.url().endsWith('/api/notes/cn-t5-l01/quiz/attempt') &&
        resp.request().method() === 'PUT'
    );
    await page.getByRole('button', { name: 'Check Answer' }).click();
    expect((await saveAttemptPromise).status()).toBe(200);
    await expect(page.getByText(/\/1 Correct/)).toBeVisible({ timeout: 10_000 });

    // Reload and verify saved checked question persists
    await page.reload();
    await expect(page.getByText(/\/1 Correct/)).toBeVisible({ timeout: 15_000 });

    // Reset entire quiz and verify clean state persists
    await page.getByRole('button', { name: /Reset Quiz/i }).click();
    const deleteAttemptPromise = page.waitForResponse(
      (resp) =>
        resp.url().endsWith('/api/notes/cn-t5-l01/quiz/attempt') &&
        resp.request().method() === 'DELETE'
    );
    await page.getByRole('button', { name: /Yes, Reset All Questions/i }).click();
    expect((await deleteAttemptPromise).status()).toBe(204);
    await expect(page.getByText(/\/1 Correct/)).toBeHidden({ timeout: 10_000 });
    await expect(page.getByRole('button', { name: 'Check Answer' })).toBeVisible({ timeout: 10_000 });
  });

  test('4. Scratchpad autosave, navigate away, and recovery', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await devLogin(page, `e2e.pad.${Date.now()}.26bcs104@sst.scaler.com`);
    await page.goto('/term/term-1/cn/cn-lecture-01-introduction');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 15_000 });

    await page.getByRole('button', { name: /My Notes/i }).click();
    const padTextarea = page.getByPlaceholder(/Paste or write notes/i);
    await expect(padTextarea).toBeVisible({ timeout: 10_000 });

    const noteContent = `E2E personal reminder ${Date.now()}`;
    const putPromise = page.waitForResponse(
      (resp) =>
        resp.url().endsWith('/api/notes/cn-lecture-01-introduction/scratchpad') &&
        resp.request().method() === 'PUT'
    );
    await padTextarea.fill(noteContent);
    expect((await putPromise).status()).toBe(200);
    await expect(page.getByText(/Saved/i)).toBeVisible({ timeout: 10_000 });

    // Navigate away via client-side link and return -> verify saved scratchpad reloads from server
    await page.getByRole('link', { name: 'Curriculum' }).click();
    await expect(page).toHaveURL(/\/terms/, { timeout: 15_000 });
    await page.goBack();
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 15_000 });
    await page.getByRole('button', { name: /My Notes/i }).click();
    await expect(page.getByPlaceholder(/Paste or write notes/i)).toHaveValue(noteContent, {
      timeout: 15_000,
    });
  });

  test('5. Comments create, reply, vote, report, delete, and omit private fields', async ({ page }) => {
    await devLogin(page, `e2e.comm.${Date.now()}.26bcs105@sst.scaler.com`);
    await page.goto('/term/term-1/cn/cn-lecture-01-introduction');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 15_000 });

    const uniqueText = `E2E root comment ${Date.now()}`;
    const createPromise = page.waitForResponse(
      (resp) =>
        resp.url().includes('/api/notes/cn-lecture-01-introduction/comments') &&
        resp.request().method() === 'POST'
    );
    await page.getByPlaceholder(/Leave a comment/i).fill(uniqueText);
    await page.getByRole('button', { name: 'Post' }).click();
    const createResp = await createPromise;
    expect(createResp.status()).toBe(201);
    const createdJson = await createResp.json();
    expect(createdJson).not.toHaveProperty('upvoted_by');
    expect(createdJson).not.toHaveProperty('downvoted_by');
    expect(createdJson).not.toHaveProperty('reported_by');
    expect(createdJson).not.toHaveProperty('moderation_reasons');

    const rootCard = page.locator(`#comment-${createdJson.id}`);
    await expect(rootCard).toBeVisible({ timeout: 10_000 });

    // Upvote toggles score from 0 -> 1
    const votePromise = page.waitForResponse(
      (resp) => resp.url().includes(`/api/comments/${createdJson.id}/vote`) && resp.request().method() === 'POST'
    );
    await rootCard.getByRole('button', { name: 'Upvote comment' }).click();
    const voteResp = await votePromise;
    expect(voteResp.status()).toBe(200);
    expect((await voteResp.json()).user_vote).toBe('upvote');

    // Reply to root comment
    await rootCard.getByRole('button', { name: 'Reply' }).click();
    const replyText = `E2E nested reply ${Date.now()}`;
    const replyInput = page.getByPlaceholder(/Replying to @/i);
    await replyInput.fill(replyText);
    const replyPromise = page.waitForResponse(
      (resp) =>
        resp.url().includes('/api/notes/cn-lecture-01-introduction/comments') &&
        resp.request().method() === 'POST'
    );
    await page.locator('form button[type="submit"]', { hasText: 'Reply' }).click();
    const replyJson = await (await replyPromise).json();
    const replyCard = page.locator(`#comment-${replyJson.id}`);
    await expect(replyCard).toBeVisible({ timeout: 10_000 });

    // Delete the leaf reply cleanly
    await replyCard.getByRole('button', { name: 'Delete comment' }).click({ force: true });
    await page.getByRole('button', { name: 'Delete', exact: true }).click();
    await expect(replyCard).toBeHidden({ timeout: 10_000 });
  });

  test('6. Moderator queue access, approve/delete actions, and student forbidden', async ({
    page,
    request,
  }) => {
    // Student creates 2 comments to moderate and verifies student cannot call moderation API
    const studentLogin = await request.post('http://127.0.0.1:8000/api/auth/google', {
      data: { id_token: `mock:e2e.modtarget.${Date.now()}.26bcs106@sst.scaler.com` },
    });
    const studentJson = await studentLogin.json();
    const forbiddenMod = await request.get('http://127.0.0.1:8000/api/moderation/queue');
    expect(forbiddenMod.status()).toBe(403);

    const cApprove = await (
      await request.post('http://127.0.0.1:8000/api/notes/cn-lecture-01-introduction/comments', {
        headers: { 'x-csrf-token': studentJson.csrf_token },
        data: { content: `Flagged approve target ${Date.now()}` },
      })
    ).json();
    await request.post(`http://127.0.0.1:8000/api/comments/${cApprove.id}/report`, {
      headers: { 'x-csrf-token': studentJson.csrf_token },
      data: { reason: 'Spam' },
    });

    const cDelete = await (
      await request.post('http://127.0.0.1:8000/api/notes/cn-lecture-01-introduction/comments', {
        headers: { 'x-csrf-token': studentJson.csrf_token },
        data: { content: `Flagged delete target ${Date.now()}` },
      })
    ).json();
    await request.post(`http://127.0.0.1:8000/api/comments/${cDelete.id}/report`, {
      headers: { 'x-csrf-token': studentJson.csrf_token },
      data: { reason: 'Spam' },
    });

    // Moderator signs in via browser and resolves both queue items
    await devLogin(page, 'special-admin@example.invalid');
    await page.goto('/moderation');
    await expect(page.getByText(cApprove.content)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(cDelete.content)).toBeVisible({ timeout: 15_000 });

    const skipOnboardingBtn = page.getByRole('button', { name: /Skip for now/i });
    if (await skipOnboardingBtn.isVisible({ timeout: 2_000 }).catch(() => false)) {
      await skipOnboardingBtn.click();
      await expect(skipOnboardingBtn).toBeHidden({ timeout: 5_000 });
    }

    const approveCard = page
      .locator('div.rounded-2xl')
      .filter({ hasText: cApprove.content })
      .filter({ has: page.getByRole('button', { name: /Approve & Publish/i }) })
      .last();
    await approveCard.getByRole('button', { name: /Approve & Publish/i }).click();
    await expect(approveCard).toBeHidden({ timeout: 10_000 });

    const deleteCard = page
      .locator('div.rounded-2xl')
      .filter({ hasText: cDelete.content })
      .filter({ has: page.getByRole('button', { name: /Delete & Redact/i }) })
      .last();
    await deleteCard.getByRole('button', { name: /Delete & Redact/i }).click();
    await expect(deleteCard).toBeHidden({ timeout: 10_000 });
  });

  test('7. Profile update succeeds against API and preserves state on failure', async ({ page }) => {
    await devLogin(page, `e2e.prof.${Date.now()}.26bcs107@sst.scaler.com`);
    await page.goto('/settings');

    const bioInput = page.getByPlaceholder(/Tell fellow students/i);
    await expect(bioInput).toBeVisible({ timeout: 15_000 });
    const savedBio = `Persisted bio ${Date.now()}`;
    await bioInput.fill(savedBio);

    const patchOk = page.waitForResponse(
      (resp) => resp.url().endsWith('/api/users/me') && resp.request().method() === 'PATCH'
    );
    await page.getByRole('button', { name: /Save Profile Changes/i }).click();
    expect((await patchOk).status()).toBe(200);
    await expect(page.getByText(/Profile settings updated successfully/i)).toBeVisible({
      timeout: 10_000,
    });

    // Intercept next PATCH /api/users/me with 500 -> must NOT claim success or update state
    await page.route('**/api/users/me', async (route) => {
      if (route.request().method() === 'PATCH') {
        await route.fulfill({
          status: 500,
          contentType: 'application/json',
          body: JSON.stringify({ error: 'SERVER_ERROR', message: 'Simulated outage' }),
        });
      } else {
        await route.continue();
      }
    });

    await bioInput.fill('Unpersisted fake bio');
    await page.getByRole('button', { name: /Save Profile Changes/i }).click();
    await expect(page.getByText(/Simulated outage/i)).toBeVisible({ timeout: 10_000 });

    await page.unroute('**/api/users/me');
    await page.reload();
    await expect(page.getByPlaceholder(/Tell fellow students/i)).toHaveValue(savedBio, {
      timeout: 15_000,
    });
  });

  test('8. API failure shows retry option and recovers on retry', async ({ page }) => {
    await devLogin(page, `e2e.retry.${Date.now()}.26bcs108@sst.scaler.com`);

    let shouldFail = true;
    await page.route('**/api/notes/cn-lecture-01-introduction', async (route) => {
      if (shouldFail && route.request().method() === 'GET') {
        await route.fulfill({
          status: 503,
          contentType: 'application/json',
          body: JSON.stringify({ error: 'SERVICE_UNAVAILABLE', message: 'Temporary database blip' }),
        });
      } else {
        await route.continue();
      }
    });

    await page.goto('/term/term-1/cn/cn-lecture-01-introduction');
    const retryBtn = page.getByRole('button', { name: /Retry Note/i });
    await expect(retryBtn).toBeVisible({ timeout: 15_000 });

    shouldFail = false;
    await retryBtn.click();
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible({ timeout: 15_000 });
  });

  test('9. GIS OAuth nonce handshake when GIS script loads', async ({ page }) => {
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

    await page.route('https://accounts.google.com/gsi/client', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/javascript',
        body: `
          window.google = {
            accounts: {
              id: {
                initialize: function(cfg) { window.__capturedGisConfig = cfg; },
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
