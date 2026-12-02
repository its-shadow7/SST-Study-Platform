import { defaultSchema } from 'rehype-sanitize';

/**
 * Explicit HAST sanitization schema for untrusted user comments rendered with
 * ReactMarkdown (without rehypeRaw). Preserves GFM, fenced/inline code blocks,
 * and remark-math classes while stripping unsafe protocols and attributes.
 */
export const commentSanitizeSchema = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: [
      ...((defaultSchema.attributes?.code as unknown[]) || []),
      ['className', /^language-./, 'math-inline', 'math-display', 'math'],
    ],
    span: [
      ...((defaultSchema.attributes?.span as unknown[]) || []),
      ['className', 'math', 'math-inline', 'math-display'],
    ],
    div: [
      ...((defaultSchema.attributes?.div as unknown[]) || []),
      ['className', 'math', 'math-display'],
    ],
    pre: [
      ...((defaultSchema.attributes?.pre as unknown[]) || []),
      ['className', /^language-./],
    ],
  },
  protocols: {
    ...defaultSchema.protocols,
    href: ['http', 'https', 'mailto'],
    src: ['https'],
  },
};

/**
 * Defense-in-depth URL protocol guard for rendered comment links.
 * Rejects empty, javascript:, data:, vbscript:, file:, and protocol-relative URLs.
 */
export function isSafeCommentHref(rawHref?: string | null): boolean {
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
