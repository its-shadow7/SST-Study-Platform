import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import worker from '../content-gateway.js';

function parseArgs(argv) {
  const opts = {};
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token.startsWith('--')) {
      const key = token.slice(2);
      const val = argv[i + 1];
      opts[key] = val ?? '';
      i += 1;
    }
  }
  return opts;
}

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString('utf8');
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const assetsRoot = path.resolve(String(opts.assets || '.'));
  const secret = opts.secret !== undefined && opts.secret !== '' ? String(opts.secret) : undefined;
  const appOrigin = String(opts['app-origin'] || 'https://sst-study-platform.vercel.app');

  const inputRaw = await readStdin();
  const requests = JSON.parse(inputRaw);
  const results = [];

  for (const item of requests) {
    const assetsCalls = [];
    const env = {
      CONTENT_CAPABILITY_SECRET: secret,
      APP_ORIGIN: appOrigin,
      ASSETS: {
        async fetch(req) {
          const u = new URL(req.url);
          assetsCalls.push(u.pathname);
          const rel = u.pathname.replace(/^\/+/, '');
          const filePath = path.resolve(assetsRoot, rel);
          if (
            !filePath.startsWith(assetsRoot + path.sep) ||
            !fs.existsSync(filePath) ||
            !fs.statSync(filePath).isFile()
          ) {
            return new Response('Not Found', { status: 404 });
          }
          const bytes = fs.readFileSync(filePath);
          return new Response(bytes, { status: 200 });
        },
      },
    };

    const req = new Request(item.url, { method: item.method || 'GET' });
    const res = await worker.fetch(req, env);
    const bodyBuf = Buffer.from(await res.arrayBuffer());
    const headers = {};
    res.headers.forEach((v, k) => {
      headers[k.toLowerCase()] = v;
    });

    results.push({
      id: item.id,
      status: res.status,
      headers,
      body_sha256: crypto.createHash('sha256').update(bodyBuf).digest('hex'),
      body_len: bodyBuf.length,
      assets_calls: assetsCalls,
    });
  }

  process.stdout.write(JSON.stringify(results));
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
