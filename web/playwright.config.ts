import { createHash, generateKeyPairSync, randomBytes } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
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
const E2E_CONTENT_PORT = Number(process.env.E2E_CONTENT_PORT || 8101);
const E2E_WEB_PORT = Number(process.env.E2E_WEB_PORT || 5179);
const E2E_API_URL = `http://127.0.0.1:${E2E_API_PORT}`;
const E2E_CONTENT_URL = `http://127.0.0.1:${E2E_CONTENT_PORT}`;
const E2E_WEB_URL = `http://localhost:${E2E_WEB_PORT}`;

const E2E_CONTENT_DIR =
  process.env.E2E_CONTENT_DIR || path.join(os.tmpdir(), 'sst-e2e-content-storage');
fs.mkdirSync(E2E_CONTENT_DIR, { recursive: true });

// Write a deterministic immutable HTML lecture fixture for E2E isolated-iframe tests
const E2E_HTML_DIR = path.join(E2E_CONTENT_DIR, 'lectures', 'e2e-isolated-html', 'versions', '1');
fs.mkdirSync(E2E_HTML_DIR, { recursive: true });
const E2E_INDEX_HTML =
  '<!doctype html><html><body><main data-sst-lecture-root><section data-sst-section-id="s1"><h2>Sandboxed HTML OK</h2><p data-sst-block-id="b1">Isolated content rendered.</p></section></main><script src="./bridge.js"></script></body></html>';
const E2E_BRIDGE_JS = `(function () {
  window.addEventListener('message', function (ev) {
    if (!ev.data || ev.data.type !== 'sst:bridge:init' || !ev.ports || !ev.ports[0]) return;
    var port = ev.ports[0];
    port.start();
    port.postMessage({
      type: 'sst:bridge:toc',
      protocolVersion: 1,
      sections: [{ sectionId: 's1', title: 'Sandboxed HTML OK', level: 2, offsetTop: 0 }]
    });
    port.postMessage({
      type: 'sst:bridge:resize',
      protocolVersion: 1,
      height: 640
    });
  });
  window.parent.postMessage({ type: 'sst:bridge:ready', protocolVersion: 1 }, '*');
})();
`;
const e2eIndexBuf = Buffer.from(E2E_INDEX_HTML, 'utf8');
fs.writeFileSync(path.join(E2E_HTML_DIR, 'index.html'), e2eIndexBuf);
fs.writeFileSync(path.join(E2E_HTML_DIR, 'bridge.js'), E2E_BRIDGE_JS, 'utf8');
fs.writeFileSync(
  path.join(E2E_HTML_DIR, 'manifest.json'),
  JSON.stringify(
    {
      note_id: 'e2e-isolated-html',
      title: 'E2E Isolated HTML Lecture',
      term: 'Term 1',
      subject_code: 'CN',
      entry_file: 'index.html',
      bridge_protocol_version: 1,
      bundle_checksum: createHash('sha256').update(e2eIndexBuf).digest('hex'),
    },
    null,
    2
  ),
  'utf8'
);

const E2E_CAPABILITY_SECRET =
  process.env.CONTENT_CAPABILITY_SECRET || randomBytes(32).toString('hex');

const e2eJwtKeys =
  process.env.JWT_PRIVATE_KEY_B64 && process.env.JWT_PUBLIC_KEY_B64
    ? {
        JWT_PRIVATE_KEY_B64: process.env.JWT_PRIVATE_KEY_B64,
        JWT_PUBLIC_KEY_B64: process.env.JWT_PUBLIC_KEY_B64,
      }
    : createEphemeralJwtKeys();

const reuseExistingServer = Boolean(process.env.E2E_REUSE_SERVERS) && !process.env.CI;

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
      reuseExistingServer,
      timeout: 60_000,
      env: {
        ENVIRONMENT: 'development',
        ALLOW_DEV_MOCK_LOGIN: 'true',
        SPECIAL_EMAILS: 'special-admin@example.invalid',
        APP_ORIGIN: E2E_WEB_URL,
        CONTENT_ORIGIN: E2E_CONTENT_URL,
        CONTENT_CAPABILITY_SECRET: E2E_CAPABILITY_SECRET,
        LECTURE_STORAGE_BACKEND: 'local',
        LECTURE_STORAGE_LOCAL_DIR: E2E_CONTENT_DIR,
        AUTO_LOAD_LOCAL_HTML_LECTURES: 'true',
        OPENAI_API_KEY: ' ',
        OPENAI_MODERATION_ENABLED: 'false',
        RATE_LIMIT_REFRESH_MAX: '200',
        MONGODB_URI: ' ',
        UPSTASH_REDIS_REST_URL: ' ',
        UPSTASH_REDIS_REST_TOKEN: ' ',
        GOOGLE_CLIENT_ID: ' ',
        ...e2eJwtKeys,
      },
    },
    {
      command: `python -m uvicorn api.content_gateway:content_app --host 127.0.0.1 --port ${E2E_CONTENT_PORT}`,
      cwd: '..',
      url: `${E2E_CONTENT_URL}/health`,
      reuseExistingServer,
      timeout: 60_000,
      env: {
        ENVIRONMENT: 'development',
        APP_ORIGIN: E2E_WEB_URL,
        CONTENT_ORIGIN: E2E_CONTENT_URL,
        CONTENT_CAPABILITY_SECRET: E2E_CAPABILITY_SECRET,
        LECTURE_STORAGE_BACKEND: 'local',
        LECTURE_STORAGE_LOCAL_DIR: E2E_CONTENT_DIR,
      },
    },
    {
      command: `node ./node_modules/vite/bin/vite.js --host localhost --port ${E2E_WEB_PORT} --strictPort`,
      url: E2E_WEB_URL,
      reuseExistingServer,
      timeout: 60_000,
      env: {
        VITE_API_PROXY_TARGET: E2E_API_URL,
        VITE_GOOGLE_CLIENT_ID: 'e2e-stub-client-id.apps.googleusercontent.com',
      },
    },
  ],
});
