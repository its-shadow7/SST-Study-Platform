import { generateKeyPairSync } from 'node:crypto';
import { defineConfig, devices } from '@playwright/test';

function createEphemeralJwtKeys() {
  const { privateKey, publicKey } = generateKeyPairSync('rsa', {
    modulusLength: 2048,
    publicKeyEncoding: { type: 'spki', format: 'pem' },
    privateKeyEncoding: { type: 'pkcs8', format: 'pem' },
  });
  return {
    JWT_PRIVATE_KEY_B64: Buffer.from(privateKey).toString('base64'),
    JWT_PUBLIC_KEY_B64: Buffer.from(publicKey).toString('base64'),
  };
}

const E2E_API_PORT = Number(process.env.E2E_API_PORT || 8100);
const E2E_WEB_PORT = Number(process.env.E2E_WEB_PORT || 5179);
const E2E_API_URL = `http://127.0.0.1:${E2E_API_PORT}`;
const E2E_WEB_URL = `http://localhost:${E2E_WEB_PORT}`;

const e2eJwtKeys =
  process.env.JWT_PRIVATE_KEY_B64 && process.env.JWT_PUBLIC_KEY_B64
    ? {
        JWT_PRIVATE_KEY_B64: process.env.JWT_PRIVATE_KEY_B64,
        JWT_PUBLIC_KEY_B64: process.env.JWT_PUBLIC_KEY_B64,
      }
    : createEphemeralJwtKeys();

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  timeout: 30_000,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: E2E_WEB_URL,
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: [
    {
      command: `python -m uvicorn api.index:app --host 127.0.0.1 --port ${E2E_API_PORT}`,
      cwd: '..',
      url: `${E2E_API_URL}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        ENVIRONMENT: 'development',
        ALLOW_DEV_MOCK_LOGIN: 'true',
        SPECIAL_EMAILS: 'special-admin@example.invalid',
        APP_ORIGIN: E2E_WEB_URL,
        MONGODB_URI: ' ',
        UPSTASH_REDIS_REST_URL: ' ',
        UPSTASH_REDIS_REST_TOKEN: ' ',
        GOOGLE_CLIENT_ID: ' ',
        ...e2eJwtKeys,
      },
    },
    {
      command: `npm run dev -- --host localhost --port ${E2E_WEB_PORT} --strictPort`,
      url: E2E_WEB_URL,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        VITE_API_PROXY_TARGET: E2E_API_URL,
      },
    },
  ],
});
