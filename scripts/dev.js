const { spawn } = require('child_process');
const path = require('path');

const rootDir = path.resolve(__dirname, '..');
const pyCmd = process.platform === 'win32' ? 'python' : 'python3';

console.log('\x1b[36m%s\x1b[0m', '>>> Starting SST Study Platform (FastAPI :8000 + Content Gateway :8001 + Vite :5173)...');

// 1. Start FastAPI main API server
const apiProc = spawn(pyCmd, ['-m', 'uvicorn', 'api.index:app', '--reload', '--port', '8000'], {
  cwd: rootDir,
  stdio: 'inherit',
  shell: true
});

// 2. Start isolated content-origin gateway for HTML lectures
const contentProc = spawn(pyCmd, ['-m', 'uvicorn', 'api.content_gateway:content_app', '--reload', '--port', '8001'], {
  cwd: rootDir,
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
