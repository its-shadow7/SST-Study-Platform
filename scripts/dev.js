const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const crypto = require('crypto');

const rootDir = path.resolve(__dirname, '..');
const pyCmd = process.platform === 'win32' ? 'python' : 'python3';

function hasEnvKey(key) {
  if (process.env[key]) return true;
  try {
    const text = fs.readFileSync(path.join(rootDir, '.env'), 'utf8');
    return text.split(/\r?\n/).some((line) => {
      const t = line.trim();
      if (!t || t.startsWith('#')) return false;
      const i = t.indexOf('=');
      if (i < 0 || t.slice(0, i).trim() !== key) return false;
      return t.slice(i + 1).trim().replace(/^['"]|['"]$/g, '') !== '';
    });
  } catch {
    return false;
  }
}

// Both Python servers must share one capability secret, otherwise tokens signed by
// :8000 fail verification on :8001 (each process would otherwise randomize its own).
const backendEnv = { ...process.env };
if (!hasEnvKey('CONTENT_CAPABILITY_SECRET')) {
  backendEnv.CONTENT_CAPABILITY_SECRET = crypto.randomBytes(32).toString('hex');
}
if (
  !hasEnvKey('LECTURE_STORAGE_BACKEND') &&
  fs.existsSync(path.join(rootDir, 'infra', 'cloudflare-worker', 'public', 'lectures'))
) {
  backendEnv.LECTURE_STORAGE_BACKEND = 'worker_assets';
}

console.log('\x1b[36m%s\x1b[0m', '>>> Starting SST Study Platform (FastAPI :8000 + Content Gateway :8001 + Vite :5173)...');

// 1. Start FastAPI main API server
const apiProc = spawn(pyCmd, ['-m', 'uvicorn', 'api.index:app', '--reload', '--port', '8000'], {
  cwd: rootDir,
  env: backendEnv,
  stdio: 'inherit',
  shell: true
});

// 2. Start isolated content-origin gateway for HTML lectures
const contentProc = spawn(pyCmd, ['-m', 'uvicorn', 'api.content_gateway:content_app', '--reload', '--port', '8001'], {
  cwd: rootDir,
  env: backendEnv,
  stdio: 'inherit',
  shell: true
});

// 3. Start Vite dev server
const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
const webProc = spawn(npmCmd, ['run', 'dev'], {
  cwd: path.join(rootDir, 'web'),
  stdio: 'inherit',
  shell: true
});

const cleanup = () => {
  console.log('\n\x1b[33m%s\x1b[0m', 'Shutting down dev servers...');
  try { apiProc.kill(); } catch {}
  try { contentProc.kill(); } catch {}
  try { webProc.kill(); } catch {}
  process.exit(0);
};

process.on('SIGINT', cleanup);
process.on('SIGTERM', cleanup);
