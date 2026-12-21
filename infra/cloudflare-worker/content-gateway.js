/**
 * Cloudflare Worker — Protected Static-Assets Lecture Content Gateway (No R2 Required)
 *
 * Bindings expected:
 * - env.ASSETS: Workers Static Assets binding (`run_worker_first = true`)
 * - env.CONTENT_CAPABILITY_SECRET: HMAC-SHA256 secret (min 32 chars) matching FastAPI
 * - env.APP_ORIGIN: Allowed parent app origin for frame-ancestors
 */

const MIME_TYPES = {
  html: 'text/html; charset=utf-8',
  js: 'application/javascript; charset=utf-8',
  mjs: 'application/javascript; charset=utf-8',
  css: 'text/css; charset=utf-8',
  json: 'application/json; charset=utf-8',
  svg: 'image/svg+xml',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  avif: 'image/avif',
  ico: 'image/x-icon',
  woff: 'font/woff',
  woff2: 'font/woff2',
  ttf: 'font/ttf',
  otf: 'font/otf',
  mp4: 'video/mp4',
  webm: 'video/webm',
  mp3: 'audio/mpeg',
  wasm: 'application/wasm',
  txt: 'text/plain; charset=utf-8',
};

const ROUTE_RE = /^\/c\/([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\/lectures\/([a-z0-9][a-z0-9-]{2,63})\/versions\/([1-9]\d{0,8})\/(.+)$/;
const SAFE_SEGMENT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const FORBIDDEN_NAMES = new Set(['_headers', '_redirects', '_worker.js', '.assetsignore']);

export function parseProtectedPath(pathname) {
  if (typeof pathname !== 'string') return null;
  const match = pathname.match(ROUTE_RE);
  if (!match) return null;

  const [, token, noteId, versionStr, rawAssetPath] = match;
  if (
    !rawAssetPath ||
    rawAssetPath.length > 512 ||
    rawAssetPath.includes('%') ||
    rawAssetPath.includes('\\')
  ) {
    return null;
  }

  const segments = rawAssetPath.split('/');
  if (segments.length > 8) {
    return null;
  }
  for (const seg of segments) {
    if (!seg || seg === '.' || seg === '..' || !SAFE_SEGMENT_RE.test(seg) || FORBIDDEN_NAMES.has(seg)) {
      return null;
    }
  }

  return {
    token,
    noteId,
    version: Number(versionStr),
    assetPath: rawAssetPath,
  };
}

function b64urlToBytes(b64url) {
  const pad = '='.repeat((4 - (b64url.length % 4)) % 4);
  const b64 = (b64url + pad).replace(/-/g, '+').replace(/_/g, '/');
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

const DEFAULT_APP_ORIGIN = 'https://sst-study-platform.vercel.app';
const ERROR_SECURITY_HEADERS = {
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
};

function errorResponse(status, body, extraHeaders = {}) {
  return new Response(body, {
    status,
    headers: {
      ...ERROR_SECURITY_HEADERS,
      ...extraHeaders,
    },
  });
}

function parseSafeAppOrigin(rawOrigin) {
  if (rawOrigin === undefined || rawOrigin === null) {
    return DEFAULT_APP_ORIGIN;
  }
  if (typeof rawOrigin !== 'string' || !rawOrigin.trim()) {
    return null;
  }
  try {
    const parsed = new URL(rawOrigin.trim());
    if ((parsed.protocol !== 'https:' && parsed.protocol !== 'http:') || parsed.origin === 'null') {
      return null;
    }
    return parsed.origin;
  } catch {
    return null;
  }
}

export async function verifyCapabilityWithDetails(
  token,
  noteId,
  version,
  secret,
  nowSec = Math.floor(Date.now() / 1000)
) {
  try {
    if (
      !token ||
      typeof token !== 'string' ||
      !secret ||
      typeof secret !== 'string' ||
      secret.length < 32 ||
      typeof noteId !== 'string' ||
      !noteId ||
      !Number.isInteger(version) ||
      version < 1 ||
      typeof nowSec !== 'number' ||
      !Number.isFinite(nowSec)
    ) {
      return { valid: false, exp: null };
    }
    const parts = token.split('.');
    if (parts.length !== 2) return { valid: false, exp: null };
    const [payloadB64, sigB64] = parts;
    if (!payloadB64 || !sigB64) return { valid: false, exp: null };

    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey(
      'raw',
      enc.encode(secret),
      { name: 'HMAC', hash: 'SHA-256' },
      false,
      ['verify']
    );
    const ok = await crypto.subtle.verify(
      'HMAC',
      key,
      b64urlToBytes(sigB64),
      enc.encode(payloadB64)
    );
    if (!ok) return { valid: false, exp: null };

    const payload = JSON.parse(new TextDecoder().decode(b64urlToBytes(payloadB64)));
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      return { valid: false, exp: null };
    }
    if (typeof payload.n !== 'string' || payload.n !== noteId) {
      return { valid: false, exp: null };
    }
    if (!Number.isInteger(payload.v) || payload.v !== version) {
      return { valid: false, exp: null };
    }
    if (
      !Number.isInteger(payload.exp) ||
      payload.exp < nowSec
    ) {
      return { valid: false, exp: null };
    }
    return { valid: true, exp: payload.exp };
  } catch {
    return { valid: false, exp: null };
  }
}

export async function verifyCapability(
  token,
  noteId,
  version,
  secret,
  nowSec = Math.floor(Date.now() / 1000)
) {
  const result = await verifyCapabilityWithDetails(token, noteId, version, secret, nowSec);
  return result.valid;
}

export default {
  async fetch(request, env) {
    if (request.method === 'OPTIONS') {
      return new Response(null, {
        status: 204,
        headers: {
          'Access-Control-Allow-Origin': '*',
          'Access-Control-Allow-Methods': 'GET, HEAD, OPTIONS',
          'Access-Control-Allow-Headers': 'Content-Type',
          'Cross-Origin-Resource-Policy': 'cross-origin',
          'X-Content-Type-Options': 'nosniff',
          'Referrer-Policy': 'no-referrer',
          'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
        },
      });
    }

    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return errorResponse(405, 'Method Not Allowed', { Allow: 'GET, HEAD, OPTIONS' });
    }

    const url = new URL(request.url);
    const parsed = parseProtectedPath(url.pathname);
    if (!parsed) {
      return errorResponse(404, 'Not Found');
    }

    const secret = typeof env?.CONTENT_CAPABILITY_SECRET === 'string' ? env.CONTENT_CAPABILITY_SECRET : '';
    const appOrigin = parseSafeAppOrigin(env?.APP_ORIGIN);
    if (secret.length < 32 || !appOrigin) {
      return errorResponse(500, 'Content gateway misconfigured');
    }

    const nowSec = Math.floor(Date.now() / 1000);
    const { token, noteId, version, assetPath } = parsed;
    const { valid, exp } = await verifyCapabilityWithDetails(token, noteId, version, secret, nowSec);
    if (!valid || exp === null) {
      return errorResponse(403, 'Forbidden');
    }

    const assetUrl = new URL(`/lectures/${noteId}/versions/${version}/${assetPath}`, url.origin);
    const assetResponse = await env.ASSETS.fetch(new Request(assetUrl.toString(), { method: 'GET' }));
    if (!assetResponse || assetResponse.status !== 200) {
      await assetResponse?.body?.cancel();
      return errorResponse(404, 'Not Found');
    }

    if (request.method === 'HEAD') {
      await assetResponse.body?.cancel();
    }

    const ext = assetPath.split('.').pop()?.toLowerCase() || '';
    const contentType =
      MIME_TYPES[ext] ||
      assetResponse.headers.get('content-type') ||
      'application/octet-stream';

    const prefixUrl = `${url.origin}/c/${token}/lectures/${noteId}/versions/${version}/`;
    const maxAge = Math.max(0, Math.min(300, Math.floor(exp - nowSec)));
    const cspParts = [
      `default-src ${prefixUrl}`,
      `script-src ${prefixUrl}`,
      `style-src ${prefixUrl} 'unsafe-inline'`,
      `img-src ${prefixUrl} data: blob:`,
      `font-src ${prefixUrl} data:`,
      `connect-src 'none'`,
      `object-src 'none'`,
      `frame-src 'none'`,
      `base-uri 'none'`,
      `form-action 'none'`,
      `frame-ancestors ${appOrigin}`,
    ];
    if (ext === 'html') {
      cspParts.push('sandbox allow-scripts');
    } else if (ext === 'svg') {
      cspParts.push('sandbox');
    }
    const csp = cspParts.join('; ');

    const responseHeaders = {
      'Content-Type': contentType,
      'Access-Control-Allow-Origin': '*',
      'Cross-Origin-Resource-Policy': 'cross-origin',
      'Cache-Control': `private, max-age=${maxAge}`,
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'no-referrer',
      'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
      'Content-Security-Policy': csp,
    };
    const upstreamLen = assetResponse.headers.get('content-length');
    if (upstreamLen && /^\d+$/.test(upstreamLen.trim())) {
      responseHeaders['Content-Length'] = upstreamLen.trim();
    }

    return new Response(request.method === 'HEAD' ? null : assetResponse.body, {
      status: 200,
      headers: responseHeaders,
    });
  },
};
