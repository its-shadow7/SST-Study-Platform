/**
 * Pure URL safety helpers free of heavy UI/syntax-highlighter imports.
 */
export function isSafeHttpsUrl(url?: string | null): url is string {
  if (!url) return false;
  const trimmed = url.trim();
  if (!trimmed) return false;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === 'https:' && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

/**
 * Defense-in-depth URL protocol guard for rendered Markdown/comment links.
 * Rejects empty, javascript:, data:, vbscript:, file:, and protocol-relative URLs.
 */
export function isSafeMarkdownHref(rawHref?: string | null): boolean {
  if (!rawHref) return false;
  const trimmed = rawHref.trim();
  if (!trimmed || trimmed.startsWith('//')) return false;
  if (trimmed.startsWith('/')) return true;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' || parsed.protocol === 'mailto:';
  } catch {
    return false;
  }
}
