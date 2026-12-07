#!/usr/bin/env node
import fs from 'node:fs';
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

function runOrThrow(cmd, args, cwd, label) {
  const res = spawnSync(cmd, args, { cwd, encoding: 'utf8' });
  if (res.status !== 0) {
    const detail = (res.stderr || res.stdout || '').trim();
    throw new Error(`${label} failed (exit ${res.status}): ${detail}`);
  }
  return (res.stdout || '').trim();
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const repoDirRaw = opts['repo-dir'];
  const lectureId = String(opts.id || '').trim();
  const actor = String(opts.actor || '').trim() || 'github-actions';
  const noPush = Boolean(opts['no-push']);

  if (!repoDirRaw || repoDirRaw === true) {
    throw new Error('--repo-dir is required.');
  }
  if (!lectureId || !/^[a-z0-9][a-z0-9-]{2,63}$/.test(lectureId)) {
    throw new Error('--id must be a valid lecture_id.');
  }

  const repoDir = path.resolve(String(repoDirRaw));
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

  // 4. Safely push without force-pushing
  if (!noPush) {
    const targetBranch =
      opts.branch && opts.branch !== true
        ? String(opts.branch).trim()
        : runOrThrow('git', ['rev-parse', '--abbrev-ref', 'HEAD'], repoDir, 'git rev-parse branch');

    if (!targetBranch || targetBranch === 'HEAD') {
      throw new Error('Cannot push from detached HEAD without explicit --branch.');
    }

    runOrThrow('git', ['fetch', 'origin', targetBranch], repoDir, `git fetch origin ${targetBranch}`);

    const remoteRef = `refs/remotes/origin/${targetBranch}`;
    const hasRemote = spawnSync('git', ['rev-parse', '--verify', remoteRef], {
      cwd: repoDir,
      encoding: 'utf8',
    });

    if (hasRemote.status === 0) {
      const ancestorCheck = spawnSync('git', ['merge-base', '--is-ancestor', remoteRef, 'HEAD'], {
        cwd: repoDir,
        encoding: 'utf8',
      });
      if (ancestorCheck.status !== 0) {
        throw new Error(
          `Private repository remote '${targetBranch}' has advanced since checkout; refusing to force-push. Re-run release on latest remote HEAD.`
        );
      }
      const headSha = runOrThrow('git', ['rev-parse', 'HEAD'], repoDir, 'git rev-parse HEAD');
      const remoteSha = runOrThrow('git', ['rev-parse', remoteRef], repoDir, 'git rev-parse remote');
      if (headSha === remoteSha) {
        console.log(`Private repository '${targetBranch}' is already up to date at ${headSha.slice(0, 12)}.`);
        return;
      }
    }

    runOrThrow('git', ['push', 'origin', `HEAD:${targetBranch}`], repoDir, `git push origin ${targetBranch}`);
    console.log(`Pushed ${lectureId} v${version} to private repo branch '${targetBranch}' (committed=${committed}).`);
  }
}

try {
  main();
} catch (err) {
  console.error(`[ERROR] ${err.message || err}`);
  process.exitCode = 1;
}
