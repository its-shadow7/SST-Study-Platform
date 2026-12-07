#!/usr/bin/env node
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CLI_PATH = path.join(__dirname, 'cli.mjs');

function parseArgs(argv) {
  const opts = {};
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token.startsWith('--')) {
      const key = token.slice(2);
      const next = argv[i + 1];
      if (!next || next.startsWith('--')) {
        opts[key] = true;
      } else {
        opts[key] = next;
        i += 1;
      }
    }
  }
  return opts;
}

function redactSecrets(text, secrets) {
  let out = String(text || '');
  for (const s of secrets) {
    if (s && s.length >= 6) {
      out = out.split(s).join('[REDACTED]');
    }
  }
  return out;
}

function runOrThrow(cmd, args, cwd, label, { env = process.env, secrets = [] } = {}) {
  const res = spawnSync(cmd, args, { cwd, encoding: 'utf8', env });
  if (res.status !== 0) {
    const detail = redactSecrets((res.stderr || res.stdout || '').trim(), secrets);
    throw new Error(`${label} failed (exit ${res.status}): ${detail}`);
  }
  return redactSecrets((res.stdout || '').trim(), secrets);
}

function createTempAskpass() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sst-git-askpass-'));
  const scriptPath = path.join(dir, 'askpass.sh');
  const scriptBody = [
    '#!/bin/sh',
    'case "$1" in',
    '  *Username*|*username*) printf "%s\\n" "x-access-token" ;;',
    '  *) printf "%s\\n" "$PRIVATE_REPO_TOKEN" ;;',
    'esac',
    '',
  ].join('\n');
  fs.writeFileSync(scriptPath, scriptBody, { mode: 0o700, encoding: 'utf8' });
  try {
    fs.chmodSync(scriptPath, 0o700);
  } catch {
    // Windows filesystems ignore POSIX chmod
  }
  return {
    scriptPath,
    cleanup() {
      fs.rmSync(dir, { recursive: true, force: true });
    },
  };
}

function pushSafely(repoDir, targetBranch, { env, secrets }) {
  runOrThrow('git', ['fetch', 'origin', targetBranch], repoDir, `git fetch origin ${targetBranch}`, {
    env,
    secrets,
  });

  const remoteRef = `refs/remotes/origin/${targetBranch}`;
  const hasRemote = spawnSync('git', ['rev-parse', '--verify', remoteRef], {
    cwd: repoDir,
    encoding: 'utf8',
    env,
  });

  if (hasRemote.status === 0) {
    const ancestorCheck = spawnSync('git', ['merge-base', '--is-ancestor', remoteRef, 'HEAD'], {
      cwd: repoDir,
      encoding: 'utf8',
      env,
    });
    if (ancestorCheck.status !== 0) {
      throw new Error(
        `Private repository remote '${targetBranch}' has advanced since checkout; refusing to force-push. Re-run release on latest remote HEAD.`
      );
    }
    const headSha = runOrThrow('git', ['rev-parse', 'HEAD'], repoDir, 'git rev-parse HEAD', { env, secrets });
    const remoteSha = runOrThrow('git', ['rev-parse', remoteRef], repoDir, 'git rev-parse remote', {
      env,
      secrets,
    });
    if (headSha === remoteSha) {
      console.log(`Private repository '${targetBranch}' is already up to date at ${headSha.slice(0, 12)}.`);
      return false;
    }
  }

  runOrThrow('git', ['push', 'origin', `HEAD:${targetBranch}`], repoDir, `git push origin ${targetBranch}`, {
    env,
    secrets,
  });
  return true;
}

function withTemporaryGitAuth(fn) {
  const token = String(process.env.PRIVATE_REPO_TOKEN || '').trim();
  const secrets = token ? [token] : [];
  if (!token) {
    return fn({ env: process.env, secrets });
  }
  const askpass = createTempAskpass();
  const authEnv = {
    ...process.env,
    GIT_ASKPASS: askpass.scriptPath,
    GIT_TERMINAL_PROMPT: '0',
    PRIVATE_REPO_TOKEN: token,
  };
  try {
    return fn({ env: authEnv, secrets });
  } finally {
    askpass.cleanup();
  }
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const repoDirRaw = opts['repo-dir'];
  const lectureId = String(opts.id || '').trim();
  const actor = String(opts.actor || '').trim() || 'github-actions';
  const noPush = Boolean(opts['no-push']);
  const recordOnly = Boolean(opts['record-only']);

  if (!repoDirRaw || repoDirRaw === true) {
    throw new Error('--repo-dir is required.');
  }
  if (!lectureId || !/^[a-z0-9][a-z0-9-]{2,63}$/.test(lectureId)) {
    throw new Error('--id must be a valid lecture_id.');
  }

  const repoDir = path.resolve(String(repoDirRaw));
  const targetBranchArg =
    opts.branch && opts.branch !== true ? String(opts.branch).trim() : null;

  if (recordOnly) {
    const recordFile = opts['record-file'];
    const recordDest = String(opts['record-dest'] || '').trim().replace(/\\/g, '/');
    if (!recordFile || recordFile === true || !fs.existsSync(String(recordFile))) {
      throw new Error('--record-file must point to an existing release-record.json file.');
    }
    if (!recordDest || !recordDest.startsWith('releases/') || recordDest.includes('..')) {
      throw new Error('--record-dest must be a safe relative path under releases/.');
    }

    withTemporaryGitAuth(({ env, secrets }) => {
      const targetBranch =
        targetBranchArg ||
        runOrThrow('git', ['rev-parse', '--abbrev-ref', 'HEAD'], repoDir, 'git rev-parse branch', {
          env,
          secrets,
        });
      if (!targetBranch || targetBranch === 'HEAD') {
        throw new Error('Cannot push from detached HEAD without explicit --branch.');
      }

      if (!noPush) {
        runOrThrow('git', ['fetch', 'origin', targetBranch], repoDir, `git fetch origin ${targetBranch}`, {
          env,
          secrets,
        });
        const remoteRef = `refs/remotes/origin/${targetBranch}`;
        const hasRemote = spawnSync('git', ['rev-parse', '--verify', remoteRef], {
          cwd: repoDir,
          encoding: 'utf8',
          env,
        });
        if (hasRemote.status === 0) {
          runOrThrow('git', ['merge', '--ff-only', remoteRef], repoDir, 'git merge --ff-only', {
            env,
            secrets,
          });
        }
      }

      const absDest = path.resolve(repoDir, recordDest);
      if (!absDest.startsWith(repoDir + path.sep)) {
        throw new Error('Unsafe record destination outside repository root.');
      }
      fs.mkdirSync(path.dirname(absDest), { recursive: true });
      fs.copyFileSync(String(recordFile), absDest);

      runOrThrow('git', ['add', '--', recordDest], repoDir, 'git add release record', { env, secrets });
      const diffCheck = spawnSync('git', ['diff', '--cached', '--quiet', '--', recordDest], {
        cwd: repoDir,
        encoding: 'utf8',
        env,
      });
      if (diffCheck.status === 1) {
        const msg = `provenance(${lectureId}): record final release outcome by ${actor}`;
        runOrThrow(
          'git',
          ['-c', 'user.name=SST Release Bot', '-c', 'user.email=release-bot@sst-study-platform.local', 'commit', '-m', msg],
          repoDir,
          'git commit release record',
          { env, secrets }
        );
      } else if (diffCheck.status !== 0) {
        throw new Error(`git diff --cached failed with status ${diffCheck.status}`);
      }

      if (!noPush) {
        pushSafely(repoDir, targetBranch, { env, secrets });
      }
      console.log(`Persisted release record for ${lectureId} at ${recordDest}.`);
    });
    return;
  }

  const publishedDir = path.join(repoDir, 'published');

  // 1. Verify published directory integrity before touching Git history
  runOrThrow('node', [CLI_PATH, 'verify-published', '--published-dir', publishedDir], repoDir, 'verify-published');

  const indexPath = path.join(publishedDir, 'index.json');
  const indexData = JSON.parse(fs.readFileSync(indexPath, 'utf8'));
  const entries = (indexData.lectures || {})[lectureId] || [];
  if (!entries.length) {
    throw new Error(`Lecture '${lectureId}' has no entries in ${indexPath}.`);
  }
  const latest = entries[entries.length - 1];
  const version = Number(latest.version);
  const checksumShort = String(latest.bundle_checksum || '').slice(0, 12);

  // 2. Ensure .gitattributes prevents CRLF mangling of published/ bundles across OSes,
  //    then stage only published/<id>/v<N>, published/index.json, and .gitattributes (if updated)
  const gitattributesPath = path.join(repoDir, '.gitattributes');
  const attrLine = 'published/** -text';
  let attrUpdated = false;
  const existingAttr = fs.existsSync(gitattributesPath)
    ? fs.readFileSync(gitattributesPath, 'utf8')
    : '';
  if (!existingAttr.split(/\r?\n/).some((line) => line.trim() === attrLine)) {
    const prefix = existingAttr && !existingAttr.endsWith('\n') ? '\n' : '';
    fs.writeFileSync(gitattributesPath, `${existingAttr}${prefix}${attrLine}\n`, 'utf8');
    attrUpdated = true;
  }

  const versionRel = path.posix.join('published', lectureId, `v${version}`);
  const indexRel = path.posix.join('published', 'index.json');
  const pathsToStage = attrUpdated ? [versionRel, indexRel, '.gitattributes'] : [versionRel, indexRel];
  runOrThrow('git', ['add', '--', ...pathsToStage], repoDir, 'git add');

  // 3. Check if anything actually changed (idempotent retry support)
  const diffCheck = spawnSync('git', ['diff', '--cached', '--quiet', '--', 'published/'], {
    cwd: repoDir,
    encoding: 'utf8',
  });

  let committed = false;
  if (diffCheck.status === 0) {
    console.log(`Release ${lectureId} v${version} (${checksumShort}) is already persisted in private repo.`);
  } else if (diffCheck.status === 1) {
    const commitMsg = `release(${lectureId}): persist immutable v${version} (${checksumShort}) by ${actor}`;
    runOrThrow(
      'git',
      [
        '-c', 'user.name=SST Release Bot',
        '-c', 'user.email=release-bot@sst-study-platform.local',
        'commit',
        '-m', commitMsg,
      ],
      repoDir,
      'git commit'
    );
    committed = true;
    console.log(`Committed ${lectureId} v${version} (${checksumShort}) to private repo.`);
  } else {
    throw new Error(`git diff --cached failed with status ${diffCheck.status}`);
  }

  // 4. Safely push without force-pushing using temporary GIT_ASKPASS credentials
  if (!noPush) {
    withTemporaryGitAuth(({ env, secrets }) => {
      const targetBranch =
        targetBranchArg ||
        runOrThrow('git', ['rev-parse', '--abbrev-ref', 'HEAD'], repoDir, 'git rev-parse branch', {
          env,
          secrets,
        });
      if (!targetBranch || targetBranch === 'HEAD') {
        throw new Error('Cannot push from detached HEAD without explicit --branch.');
      }
      const pushed = pushSafely(repoDir, targetBranch, { env, secrets });
      if (pushed) {
        console.log(`Pushed ${lectureId} v${version} to private repo branch '${targetBranch}' (committed=${committed}).`);
      }
    });
  }
}

try {
  main();
} catch (err) {
  const token = String(process.env.PRIVATE_REPO_TOKEN || '').trim();
  const msg = redactSecrets(err.message || String(err), token ? [token] : []);
  console.error(`[ERROR] ${msg}`);
  process.exitCode = 1;
}
