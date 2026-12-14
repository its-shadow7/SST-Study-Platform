import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { validateLectureDir } from './validator.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const BRIDGE_ENTRY = path.join(REPO_ROOT, 'packages', 'lecture-bridge', 'index.ts');
const THEME_ENTRY = path.join(REPO_ROOT, 'packages', 'lecture-theme', 'index.css');
const THEME_DIR = path.join(REPO_ROOT, 'packages', 'lecture-theme');
const DEFAULT_LECTURES_DIR = path.join(REPO_ROOT, 'content', 'lectures');
const TEMPLATES_DIR = path.join(REPO_ROOT, 'content', 'templates');
const PUBLISHED_DIR = path.join(REPO_ROOT, 'content', 'published');
const WORKER_ASSETS_DIR = path.join(REPO_ROOT, 'infra', 'cloudflare-worker', 'public');
const NOTE_ID_RE = /^[a-z0-9][a-z0-9-]{2,63}$/;
const SAFE_SEGMENT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const FORBIDDEN_NAMES = new Set(['_headers', '_redirects', '_worker.js', '.assetsignore']);
const MAX_ASSET_FILES = 20000;
const MAX_FILE_BYTES = 25 * 1024 * 1024;

function parseArgs(argv) {
  const [command, ...rest] = argv;
  const opts = {};
  for (let i = 0; i < rest.length; i += 1) {
    const token = rest[i];
    if (token.startsWith('--')) {
      const key = token.slice(2);
      const next = rest[i + 1];
      if (!next || next.startsWith('--')) {
        opts[key] = true;
      } else {
        opts[key] = next;
        i += 1;
      }
    }
  }
  return { command, opts };
}

function getLecturesDir(opts) {
  return opts['lectures-dir'] ? path.resolve(String(opts['lectures-dir'])) : DEFAULT_LECTURES_DIR;
}

function requireLectureId(opts) {
  const id = String(opts.id || '').trim();
  if (!id || !/^[a-z0-9][a-z0-9-]{2,63}$/.test(id)) {
    throw new Error('Provide a valid --id (lowercase letters, digits, hyphens, e.g. --id cn-t5-l06).');
  }
  return id;
}

async function loadVite() {
  const viteEntry = path.join(REPO_ROOT, 'web', 'node_modules', 'vite', 'dist', 'node', 'index.js');
  if (!fs.existsSync(viteEntry)) {
    throw new Error('Vite not found in web/node_modules. Run `npm --prefix web install` first.');
  }
  return import(pathToFileURL(viteEntry).href);
}

function copyDirWithPlaceholders(srcDir, destDir, replacements) {
  fs.mkdirSync(destDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    const srcPath = path.join(srcDir, entry.name);
    const destPath = path.join(destDir, entry.name);
    if (entry.isDirectory()) {
      copyDirWithPlaceholders(srcPath, destPath, replacements);
    } else {
      const ext = path.extname(entry.name).toLowerCase();
      if (['.html', '.json', '.ts', '.js', '.css', '.md', '.svg'].includes(ext)) {
        let content = fs.readFileSync(srcPath, 'utf8');
        for (const [token, val] of Object.entries(replacements)) {
          content = content.split(token).join(val);
        }
        fs.writeFileSync(destPath, content, 'utf8');
      } else {
        fs.copyFileSync(srcPath, destPath);
      }
    }
  }
}

function walkFilesSorted(dirPath, baseDir = dirPath) {
  const results = [];
  const entries = fs.readdirSync(dirPath, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
  for (const entry of entries) {
    const full = path.join(dirPath, entry.name);
    if (entry.isSymbolicLink()) {
      throw new Error(`Symlink rejected in lecture bundle: ${full}`);
    }
    if (entry.isDirectory()) {
      results.push(...walkFilesSorted(full, baseDir));
    } else {
      const rel = path.relative(baseDir, full).replace(/\\/g, '/');
      if (rel !== 'manifest.json') {
        results.push({ rel, full });
      }
    }
  }
  return results;
}

function writeDeterministicManifest(distDir, metadata) {
  const files = walkFilesSorted(distDir).map(({ rel, full }) => {
    const buf = fs.readFileSync(full);
    const sha256 = crypto.createHash('sha256').update(buf).digest('hex');
    return { path: rel, bytes: buf.length, sha256 };
  });

  const bundleHasher = crypto.createHash('sha256');
  for (const file of files) {
    bundleHasher.update(`${file.path}:${file.bytes}:${file.sha256}\n`);
  }
  const bundleChecksum = bundleHasher.digest('hex');

  const manifest = {
    schema_version: 1,
    note_id: metadata.note_id,
    title: metadata.title,
    subject_code: metadata.subject_code,
    term: metadata.term,
    bridge_protocol_version: metadata.bridge_protocol_version,
    entry_file: 'index.html',
    bundle_checksum: bundleChecksum,
    files,
  };

  fs.writeFileSync(path.join(distDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', 'utf8');
  return manifest;
}

function getPublishedDir(opts) {
  return opts['published-dir'] ? path.resolve(String(opts['published-dir'])) : PUBLISHED_DIR;
}

function assertSafeRelPath(rel) {
  if (typeof rel !== 'string' || !rel || rel.includes('%') || rel.includes('\\') || rel.startsWith('/')) {
    throw new Error(`Unsafe asset path: "${rel}"`);
  }
  const segments = rel.split('/');
  for (const seg of segments) {
    if (!seg || seg === '.' || seg === '..' || !SAFE_SEGMENT_RE.test(seg) || FORBIDDEN_NAMES.has(seg)) {
      throw new Error(`Forbidden or unsafe asset path segment "${seg}" in "${rel}"`);
    }
  }
}

function assertContainedRealPath(rootDir, relPath) {
  const realRoot = fs.realpathSync(rootDir);
  let cursor = rootDir;
  for (const seg of relPath.split('/')) {
    cursor = path.join(cursor, seg);
    let st;
    try {
      st = fs.lstatSync(cursor);
    } catch (err) {
      if (err && err.code === 'ENOENT') {
        break;
      }
      throw err;
    }
    if (st.isSymbolicLink()) {
      throw new Error(`Symlink rejected in lecture bundle: ${relPath}`);
    }
  }
  const target = path.resolve(realRoot, relPath);
  if (!fs.existsSync(target)) {
    return target;
  }
  const realTarget = fs.realpathSync(target);
  if (realTarget !== realRoot && !realTarget.startsWith(realRoot + path.sep)) {
    throw new Error(`Path escapes bundle root: ${relPath}`);
  }
  return realTarget;
}

function verifyBundleDir(dir, expectedNoteId, { maxFileBytes = MAX_FILE_BYTES } = {}) {
  const manifestPath = assertContainedRealPath(dir, 'manifest.json');
  if (!fs.existsSync(manifestPath) || !fs.statSync(manifestPath).isFile()) {
    throw new Error(`Missing manifest.json in ${dir}`);
  }
  let manifest;
  try {
    manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  } catch (err) {
    throw new Error(`Invalid manifest.json in ${dir}: ${err.message}`);
  }
  if (manifest.note_id !== expectedNoteId) {
    throw new Error(`Manifest note_id "${manifest.note_id}" does not match "${expectedNoteId}".`);
  }
  if (!Array.isArray(manifest.files) || manifest.files.length === 0) {
    throw new Error(`Manifest in ${dir} contains no files.`);
  }

  let hasIndex = false;
  const listedPaths = new Set();
  const bundleHasher = crypto.createHash('sha256');

  for (const entry of manifest.files) {
    const rel = String(entry.path || '');
    assertSafeRelPath(rel);
    if (listedPaths.has(rel)) {
      throw new Error(`Duplicate manifest entry "${rel}" in ${dir}`);
    }
    listedPaths.add(rel);
    if (rel === 'index.html') hasIndex = true;

    const fullPath = assertContainedRealPath(dir, rel);
    if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
      throw new Error(`Manifest file missing on disk: ${rel} in ${dir}`);
    }
    const buf = fs.readFileSync(fullPath);
    if (buf.length > maxFileBytes) {
      throw new Error(`File "${rel}" (${buf.length} bytes) exceeds max file size (${maxFileBytes} bytes).`);
    }
    if (buf.length !== Number(entry.bytes)) {
      throw new Error(`Byte size mismatch for "${rel}" in ${dir} (expected ${entry.bytes}, got ${buf.length}).`);
    }
    const actualSha = crypto.createHash('sha256').update(buf).digest('hex');
    if (actualSha !== entry.sha256) {
      throw new Error(`SHA-256 checksum mismatch for "${rel}" in ${dir}.`);
    }
    bundleHasher.update(`${rel}:${buf.length}:${actualSha}\n`);
  }

  if (!hasIndex) {
    throw new Error(`Manifest in ${dir} must include index.html.`);
  }
  if (bundleHasher.digest('hex') !== manifest.bundle_checksum) {
    throw new Error(`Overall bundle_checksum mismatch in ${dir}.`);
  }

  const diskFiles = walkFilesSorted(dir);
  for (const { rel } of diskFiles) {
    if (!listedPaths.has(rel)) {
      throw new Error(`Unlisted file "${rel}" present in bundle directory ${dir}.`);
    }
  }

  return manifest;
}

function loadPublishedIndex(publishedDir) {
  const indexPath = path.join(publishedDir, 'index.json');
  if (!fs.existsSync(indexPath)) {
    return { schema_version: 1, lectures: {} };
  }
  const data = JSON.parse(fs.readFileSync(indexPath, 'utf8'));
  if (!data || data.schema_version !== 1 || !data.lectures || typeof data.lectures !== 'object' || Array.isArray(data.lectures)) {
    throw new Error(`Invalid published index schema at ${indexPath}`);
  }
  return data;
}

function writePublishedIndex(publishedDir, indexData) {
  fs.mkdirSync(publishedDir, { recursive: true });
  const indexPath = path.join(publishedDir, 'index.json');
  const serialized = JSON.stringify(indexData, null, 2).replace(/\r\n/g, '\n') + '\n';
  fs.writeFileSync(indexPath, serialized, 'utf8');
}

function verifyPublished(publishedDir, { maxFiles = MAX_ASSET_FILES, maxFileBytes = MAX_FILE_BYTES } = {}) {
  const index = loadPublishedIndex(publishedDir);
  const lectureIds = Object.keys(index.lectures);

  if (fs.existsSync(publishedDir)) {
    const allowedRoot = new Set(['index.json', 'README.md', ...lectureIds]);
    for (const entry of fs.readdirSync(publishedDir, { withFileTypes: true })) {
      if (!allowedRoot.has(entry.name)) {
        throw new Error(`Unexpected entry "${entry.name}" in published root ${publishedDir}.`);
      }
      if (lectureIds.includes(entry.name) && !entry.isDirectory()) {
        throw new Error(`Published lecture entry "${entry.name}" must be a directory.`);
      }
    }
  }

  let versionCount = 0;
  let totalFiles = 0;
  let totalBytes = 0;

  for (const noteId of lectureIds) {
    if (!NOTE_ID_RE.test(noteId)) {
      throw new Error(`Invalid note_id "${noteId}" in published index.`);
    }
    const entries = index.lectures[noteId];
    if (!Array.isArray(entries) || entries.length === 0) {
      throw new Error(`Published index entry for "${noteId}" must be a non-empty array.`);
    }

    const lecturePubDir = path.join(publishedDir, noteId);
    if (!fs.existsSync(lecturePubDir) || !fs.statSync(lecturePubDir).isDirectory()) {
      throw new Error(`Missing published directory for "${noteId}" at ${lecturePubDir}.`);
    }

    const expectedDirs = new Set();
    for (let i = 0; i < entries.length; i += 1) {
      const entry = entries[i];
      const expectedVer = i + 1;
      if (Number(entry.version) !== expectedVer) {
        throw new Error(`Non-contiguous version for "${noteId}": expected ${expectedVer}, found ${entry.version}.`);
      }
      const vDirName = `v${expectedVer}`;
      expectedDirs.add(vDirName);
      const vDir = path.join(lecturePubDir, vDirName);
      if (!fs.existsSync(vDir) || !fs.statSync(vDir).isDirectory()) {
        throw new Error(`Missing version directory ${vDir}.`);
      }

      const manifest = verifyBundleDir(vDir, noteId, { maxFileBytes });
      if (manifest.bundle_checksum !== entry.bundle_checksum) {
        throw new Error(`Index checksum mismatch for "${noteId}" v${expectedVer}.`);
      }

      const manifestBytes = fs.statSync(path.join(vDir, 'manifest.json')).size;
      const filesInVer = manifest.files.length + 1;
      const bytesInVer = manifest.files.reduce((acc, f) => acc + Number(f.bytes), 0) + manifestBytes;
      totalFiles += filesInVer;
      totalBytes += bytesInVer;
      versionCount += 1;
    }

    for (const child of fs.readdirSync(lecturePubDir, { withFileTypes: true })) {
      if (!expectedDirs.has(child.name) || !child.isDirectory()) {
        throw new Error(`Unexpected entry "${child.name}" in ${lecturePubDir}.`);
      }
    }
  }

  if (totalFiles > maxFiles) {
    throw new Error(`Total published files (${totalFiles}) exceeds limit (${maxFiles}).`);
  }

  return {
    lectures: lectureIds.length,
    versions: versionCount,
    files: totalFiles,
    bytes: totalBytes,
  };
}

async function cmdNew(opts) {
  const id = requireLectureId(opts);
  const templateName = String(opts.template || 'basic');
  const templateDir = path.join(TEMPLATES_DIR, templateName);
  if (!fs.existsSync(templateDir)) {
    throw new Error(`Unknown template "${templateName}". Expected "basic" or "interactive".`);
  }
  const targetDir = path.join(getLecturesDir(opts), id);
  if (fs.existsSync(targetDir)) {
    throw new Error(`Lecture directory already exists: ${targetDir}`);
  }

  copyDirWithPlaceholders(templateDir, targetDir, {
    '{{LECTURE_ID}}': id,
    '{{LECTURE_TITLE}}': String(opts.title || `Lecture ${id.toUpperCase()}`),
    '{{SUBJECT_CODE}}': String(opts.subject || 'CS'),
    '{{TERM}}': String(opts.term || 'Term 5'),
  });

  console.log(`Created lecture "${id}" from "${templateName}" template at ${targetDir}`);
}

function cmdValidate(opts) {
  const id = requireLectureId(opts);
  const lectureDir = path.join(getLecturesDir(opts), id);
  const strictQuality = Boolean(opts['strict-quality']);
  const res = validateLectureDir(lectureDir, id, { strictQuality });

  for (const warn of res.warnings) {
    console.warn(`[WARN] ${warn}`);
  }
  if (!res.ok) {
    for (const err of res.errors) {
      console.error(`[ERROR] ${err}`);
    }
    process.exitCode = 1;
    return false;
  }
  console.log(`Lecture "${id}" passed validation.`);
  return true;
}

async function cmdBuild(opts) {
  const id = requireLectureId(opts);
  const lectureDir = path.join(getLecturesDir(opts), id);
  const strictQuality = Boolean(opts['strict-quality']);
  const validation = validateLectureDir(lectureDir, id, { strictQuality });
  for (const warn of validation.warnings) {
    console.warn(`[WARN] ${warn}`);
  }
  if (!validation.ok) {
    for (const err of validation.errors) {
      console.error(`[ERROR] ${err}`);
    }
    process.exitCode = 1;
    return null;
  }

  const { build } = await loadVite();
  const distDir = path.join(lectureDir, 'dist');
  await build({
    root: lectureDir,
    base: './',
    logLevel: 'silent',
    resolve: {
      alias: [
        { find: '@sst/lecture-bridge', replacement: BRIDGE_ENTRY },
        { find: /^@sst\/lecture-theme$/, replacement: THEME_ENTRY },
        { find: '@sst/lecture-theme', replacement: THEME_DIR },
      ],
    },
    build: {
      outDir: distDir,
      emptyOutDir: true,
      sourcemap: false,
      rollupOptions: {
        output: {
          entryFileNames: 'assets/[name]-[hash].js',
          chunkFileNames: 'assets/[name]-[hash].js',
          assetFileNames: 'assets/[name]-[hash][extname]',
        },
      },
    },
  });

  const manifest = writeDeterministicManifest(distDir, validation.metadata);
  console.log(`Built "${id}" -> ${distDir} (checksum: ${manifest.bundle_checksum})`);
  return manifest;
}

async function cmdDev(opts) {
  const id = requireLectureId(opts);
  const lectureDir = path.join(getLecturesDir(opts), id);
  const validation = validateLectureDir(lectureDir, id);
  if (!validation.ok) {
    for (const err of validation.errors) {
      console.error(`[ERROR] ${err}`);
    }
    process.exitCode = 1;
    return;
  }

  const { createServer } = await loadVite();
  const port = Number(opts.port || 4173);
  const server = await createServer({
    root: lectureDir,
    base: '/',
    resolve: {
      alias: [
        { find: '@sst/lecture-bridge', replacement: BRIDGE_ENTRY },
        { find: /^@sst\/lecture-theme$/, replacement: THEME_ENTRY },
        { find: '@sst/lecture-theme', replacement: THEME_DIR },
      ],
    },
    server: {
      host: '127.0.0.1',
      port,
      strictPort: true,
    },
  });
  await server.listen();
  console.log(`Lecture "${id}" dev server running at http://127.0.0.1:${port}/`);
}

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.woff2': 'font/woff2',
};

function cmdPreview(opts) {
  const id = requireLectureId(opts);
  const distDir = path.join(getLecturesDir(opts), id, 'dist');
  if (!fs.existsSync(path.join(distDir, 'index.html'))) {
    throw new Error(`No build found at ${distDir}. Run lecture:build first.`);
  }
  const port = Number(opts.port || 4174);
  const resolvedRoot = path.resolve(distDir);

  const server = http.createServer((req, res) => {
    const reqUrl = (req.url || '/').split('?')[0];
    const relPath = reqUrl === '/' ? 'index.html' : reqUrl.replace(/^\/+/, '');
    let targetPath;
    try {
      assertSafeRelPath(relPath);
      targetPath = assertContainedRealPath(resolvedRoot, relPath);
    } catch {
      res.writeHead(403, { 'Content-Type': 'text/plain' });
      res.end('Forbidden');
      return;
    }
    if (!fs.existsSync(targetPath) || fs.statSync(targetPath).isDirectory()) {
      res.writeHead(404, { 'Content-Type': 'text/plain' });
      res.end('Not found');
      return;
    }
    const ext = path.extname(targetPath).toLowerCase();
    res.writeHead(200, {
      'Content-Type': MIME_TYPES[ext] || 'application/octet-stream',
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'no-referrer',
      'Cache-Control': 'private, no-store',
    });
    fs.createReadStream(targetPath).pipe(res);
  });

  server.listen(port, '127.0.0.1', () => {
    console.log(`Lecture "${id}" production preview running at http://127.0.0.1:${port}/`);
  });
}

function computeDirSha256(dirPath, { excludeNames = new Set(['dist', 'node_modules']) } = {}) {
  const hasher = crypto.createHash('sha256');
  const entries = [];
  function walk(curDir) {
    for (const entry of fs.readdirSync(curDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (excludeNames.has(entry.name)) continue;
      const full = path.join(curDir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else {
        const rel = path.relative(dirPath, full).replace(/\\/g, '/');
        entries.push({ rel, full });
      }
    }
  }
  if (fs.existsSync(dirPath)) {
    walk(dirPath);
  }
  for (const { rel, full } of entries) {
    const buf = fs.readFileSync(full);
    const sha = crypto.createHash('sha256').update(buf).digest('hex');
    hasher.update(`${rel}:${buf.length}:${sha}\n`);
  }
  return hasher.digest('hex');
}

function detectPrivateRepoCommit(lectureDir) {
  try {
    const resolvedDir = fs.realpathSync(lectureDir);
    const resolvedPublicRoot = fs.realpathSync(REPO_ROOT);
    const topRes = spawnSync('git', ['rev-parse', '--show-toplevel'], { cwd: resolvedDir, encoding: 'utf8' });
    if (topRes.status !== 0 || !topRes.stdout) return null;
    const topLevel = fs.realpathSync(topRes.stdout.trim());
    if (path.resolve(topLevel) === path.resolve(resolvedPublicRoot)) {
      return null;
    }
    const shaRes = spawnSync('git', ['rev-parse', 'HEAD'], { cwd: resolvedDir, encoding: 'utf8' });
    if (shaRes.status === 0 && shaRes.stdout) {
      return shaRes.stdout.trim() || null;
    }
  } catch {
    return null;
  }
  return null;
}

function cmdRelease(opts) {
  const id = requireLectureId(opts);
  const distDir = path.join(getLecturesDir(opts), id, 'dist');
  const publishedDir = getPublishedDir(opts);

  if (!fs.existsSync(path.join(distDir, 'manifest.json'))) {
    throw new Error(`Missing built manifest at ${path.join(distDir, 'manifest.json')}. Run lecture:build first.`);
  }
  const manifest = verifyBundleDir(distDir, id);
  const index = loadPublishedIndex(publishedDir);
  const existing = index.lectures[id] || [];
  const latest = existing.length > 0 ? existing[existing.length - 1] : null;

  if (latest && latest.bundle_checksum === manifest.bundle_checksum) {
    console.log(`Lecture "${id}" unchanged; already released as v${latest.version}.`);
    return;
  }

  const nextVersion = latest ? Number(latest.version) + 1 : 1;
  const targetDir = path.join(publishedDir, id, `v${nextVersion}`);
  if (fs.existsSync(targetDir)) {
    throw new Error(`Published version directory already exists: ${targetDir}`);
  }

  fs.mkdirSync(targetDir, { recursive: true });
  for (const entry of manifest.files) {
    const src = path.join(distDir, entry.path);
    const dst = path.join(targetDir, entry.path);
    fs.mkdirSync(path.dirname(dst), { recursive: true });
    fs.copyFileSync(src, dst);
  }
  fs.copyFileSync(path.join(distDir, 'manifest.json'), path.join(targetDir, 'manifest.json'));

  // Verify copied bundle byte-for-byte
  verifyBundleDir(targetDir, id);

  let publicToolCommit = null;
  try {
    const gitRes = spawnSync('git', ['rev-parse', 'HEAD'], { cwd: REPO_ROOT, encoding: 'utf8' });
    if (gitRes.status === 0 && gitRes.stdout) {
      publicToolCommit = gitRes.stdout.trim() || null;
    }
  } catch {
    publicToolCommit = null;
  }

  const lectureDir = path.join(getLecturesDir(opts), id);
  const explicitSourceCommit =
    opts['source-commit'] !== undefined && opts['source-commit'] !== true
      ? String(opts['source-commit']).trim() || null
      : null;
  const privateSourceCommit = explicitSourceCommit || detectPrivateRepoCommit(lectureDir);
  const sourceRepo =
    opts['source-repo'] !== undefined && opts['source-repo'] !== true
      ? String(opts['source-repo']).trim() || null
      : null;
  const releasedBy =
    opts.actor !== undefined && opts.actor !== true
      ? String(opts.actor).trim() || null
      : null;

  const sourceSha256 = computeDirSha256(lectureDir);
  const manifestBytes = fs.statSync(path.join(targetDir, 'manifest.json')).size;
  const totalBytes = manifest.files.reduce((acc, f) => acc + Number(f.bytes), 0) + manifestBytes;

  index.lectures[id] = [
    ...existing,
    {
      version: nextVersion,
      bundle_checksum: manifest.bundle_checksum,
      file_count: manifest.files.length + 1,
      total_bytes: totalBytes,
      released_at: new Date().toISOString(),
      source_repo: sourceRepo,
      source_commit: privateSourceCommit,
      tool_commit: publicToolCommit,
      source_sha256: sourceSha256,
      node_version: process.version,
      released_by: releasedBy,
    },
  ];
  writePublishedIndex(publishedDir, index);

  console.log(`Released "${id}" v${nextVersion} -> ${targetDir} (checksum: ${manifest.bundle_checksum})`);
  console.log('Next steps:');
  console.log(`  1. Back up private content/published/${id}/v${nextVersion} and content/published/index.json to your private content store`);
  console.log('  2. Run: npm run content:assets');
  console.log('  3. Run: npm run worker:deploy');
  console.log(`  4. Run: npm run lecture:publish -- --id ${id}`);
}

function cmdVerifyPublished(opts) {
  const publishedDir = getPublishedDir(opts);
  const maxFiles = opts['max-files'] ? Number(opts['max-files']) : MAX_ASSET_FILES;
  const maxFileBytes = opts['max-file-bytes'] ? Number(opts['max-file-bytes']) : MAX_FILE_BYTES;
  try {
    const summary = verifyPublished(publishedDir, { maxFiles, maxFileBytes });
    console.log(
      `Verified ${summary.lectures} lecture(s), ${summary.versions} version(s), ${summary.files} file(s), ${summary.bytes} byte(s).`
    );
  } catch (err) {
    console.error(`[ERROR] ${err.message || err}`);
    process.exitCode = 1;
  }
}

function cmdWorkerAssets(opts) {
  const publishedDir = getPublishedDir(opts);
  const maxFiles = opts['max-files'] ? Number(opts['max-files']) : MAX_ASSET_FILES;
  const maxFileBytes = opts['max-file-bytes'] ? Number(opts['max-file-bytes']) : MAX_FILE_BYTES;

  const summary = verifyPublished(publishedDir, { maxFiles, maxFileBytes });
  const minLectures = opts['min-lectures'] ? Number(opts['min-lectures']) : 1;
  if (!opts['allow-empty'] && summary.lectures < minLectures) {
    throw new Error(
      `Refusing to assemble Worker assets with ${summary.lectures} lecture(s) (minimum required: ${minLectures}). ` +
      'Sync private content/published/ first or pass --allow-empty explicitly.'
    );
  }
  const outDir = opts.out ? path.resolve(String(opts.out)) : WORKER_ASSETS_DIR;
  const contentRoot = path.join(REPO_ROOT, 'content');

  if (
    outDir === REPO_ROOT ||
    REPO_ROOT.startsWith(outDir + path.sep) ||
    outDir === contentRoot ||
    outDir.startsWith(contentRoot + path.sep)
  ) {
    throw new Error(`Refusing unsafe worker-assets output directory: ${outDir}`);
  }

  fs.rmSync(outDir, { recursive: true, force: true });
  fs.mkdirSync(path.join(outDir, 'lectures'), { recursive: true });

  const index = loadPublishedIndex(publishedDir);
  for (const [noteId, entries] of Object.entries(index.lectures)) {
    for (const entry of entries) {
      const vDir = path.join(publishedDir, noteId, `v${entry.version}`);
      const manifest = JSON.parse(fs.readFileSync(path.join(vDir, 'manifest.json'), 'utf8'));
      const destBase = path.join(outDir, 'lectures', noteId, 'versions', String(entry.version));
      fs.mkdirSync(destBase, { recursive: true });

      for (const fileEntry of manifest.files) {
        const src = path.join(vDir, fileEntry.path);
        const dst = path.join(destBase, fileEntry.path);
        fs.mkdirSync(path.dirname(dst), { recursive: true });
        fs.copyFileSync(src, dst);
      }
      fs.copyFileSync(path.join(vDir, 'manifest.json'), path.join(destBase, 'manifest.json'));
    }
  }

  let toolCommit = null;
  try {
    const gitRes = spawnSync('git', ['rev-parse', 'HEAD'], { cwd: REPO_ROOT, encoding: 'utf8' });
    if (gitRes.status === 0 && gitRes.stdout) {
      toolCommit = gitRes.stdout.trim() || null;
    }
  } catch {
    toolCommit = null;
  }

  const provenance = {
    schema_version: 2,
    generated_at: new Date().toISOString(),
    public_tool_commit: toolCommit,
    node_version: process.version,
    summary,
    lectures: Object.fromEntries(
      Object.entries(index.lectures).map(([nid, entries]) => {
        const latest = entries[entries.length - 1];
        return [
          nid,
          {
            latest_version: latest.version,
            bundle_checksum: latest.bundle_checksum,
            source_repo: latest.source_repo || null,
            source_commit: latest.source_commit || null,
            source_sha256: latest.source_sha256 || null,
            released_by: latest.released_by || null,
          },
        ];
      })
    ),
  };
  fs.writeFileSync(path.join(outDir, 'release-provenance.json'), JSON.stringify(provenance, null, 2) + '\n', 'utf8');

  const pct = ((summary.files / maxFiles) * 100).toFixed(2);
  const mib = (summary.bytes / (1024 * 1024)).toFixed(2);
  console.log(`Assembled ${summary.files} assets (${pct}% of ${maxFiles.toLocaleString('en-US')} free-plan limit), ${mib} MiB`);
}

function cmdPublish(opts) {
  const id = requireLectureId(opts);
  const scriptPath = path.join(REPO_ROOT, 'scripts', 'publish_lecture.py');
  if (!fs.existsSync(scriptPath)) {
    throw new Error('Publish script scripts/publish_lecture.py is not available yet.');
  }
  const pyArgs = [scriptPath, '--id', id];
  if (opts.version !== undefined && opts.version !== true) {
    pyArgs.push('--version', String(opts.version));
  }
  if (opts.actor !== undefined && opts.actor !== true) {
    pyArgs.push('--actor', String(opts.actor));
  }
  const res = spawnSync('python', pyArgs, { stdio: 'inherit' });
  process.exitCode = res.status ?? 1;
}

async function main() {
  const { command, opts } = parseArgs(process.argv.slice(2));
  switch (command) {
    case 'new':
      await cmdNew(opts);
      break;
    case 'validate':
      cmdValidate(opts);
      break;
    case 'dev':
      await cmdDev(opts);
      break;
    case 'build':
      await cmdBuild(opts);
      break;
    case 'preview':
      cmdPreview(opts);
      break;
    case 'release':
      cmdRelease(opts);
      break;
    case 'verify-published':
      cmdVerifyPublished(opts);
      break;
    case 'worker-assets':
      cmdWorkerAssets(opts);
      break;
    case 'publish':
      cmdPublish(opts);
      break;
    default:
      console.error('Usage: node scripts/lectures/cli.mjs <new|validate|dev|build|preview|release|verify-published|worker-assets|publish> [--id <lecture-id>]');
      process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error(err.message || err);
  process.exitCode = 1;
});
