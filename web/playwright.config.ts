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
    baseURL: 'http://localhost:5173',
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
      command: 'python -m uvicorn api.index:app --host 127.0.0.1 --port 8000',
      cwd: '..',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      env: {
        ENVIRONMENT: 'development',
        ALLOW_DEV_MOCK_LOGIN: 'true',
        SPECIAL_EMAILS: 'special-admin@example.invalid',
        MONGODB_URI: ' ',
        UPSTASH_REDIS_REST_URL: ' ',
        UPSTASH_REDIS_REST_TOKEN: ' ',
        GOOGLE_CLIENT_ID: ' ',
        ...e2eJwtKeys,
      },
    },
    {
      command: 'npm run dev -- --port 5173 --strictPort',
      url: 'http://localhost:5173',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});
