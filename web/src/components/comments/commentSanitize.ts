import { defaultSchema } from 'rehype-sanitize';
import { isSafeMarkdownHref } from '@/shared/lib/url';

/**
 * Explicit HAST sanitization schema for untrusted user comments rendered with
 * ReactMarkdown (without rehypeRaw). Preserves GFM, fenced/inline code blocks,
 * and remark-math classes while stripping `<img>` tags (preventing passive IP
 * tracking and unmoderated external media injection) and unsafe protocols.
 */
export const commentSanitizeSchema = {
  ...defaultSchema,
  tagNames: (defaultSchema.tagNames || []).filter((tag) => tag !== 'img'),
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
  },
};

export const isSafeCommentHref = isSafeMarkdownHref;
