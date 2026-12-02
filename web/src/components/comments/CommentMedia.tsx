import React, { useState } from 'react';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { vscDarkPlus } from 'react-syntax-highlighter/dist/esm/styles/prism';
import { Copy, Check } from 'lucide-react';

export const CommentCodeBlock: React.FC<{ language: string; value: string }> = ({
  language,
  value,
}) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard API may be blocked in restricted contexts
    }
  };

  return (
    <div className="relative group my-2.5 rounded-xl overflow-hidden border border-white/10 bg-[#0c0c0f]">
      <div className="flex items-center justify-between px-3 py-1.5 bg-white/[0.03] border-b border-white/[0.06] text-[11px] text-zinc-400 font-mono select-none">
        <span className="uppercase tracking-wider font-semibold text-zinc-400">
          {language || 'code'}
        </span>
        <button
          onClick={handleCopy}
          aria-label="Copy code block"
          className="flex items-center gap-1 px-2 py-0.5 rounded border border-white/10 bg-white/5 hover:bg-white/10 text-zinc-300 text-[10px] transition-all"
        >
          {copied ? (
            <>
              <Check className="w-3 h-3 text-emerald-400" />
              <span className="text-emerald-400 font-medium">Copied!</span>
            </>
          ) : (
            <>
              <Copy className="w-3 h-3 text-zinc-400" />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>
      <div className="p-3 overflow-x-auto text-xs font-mono">
        <SyntaxHighlighter
          language={language || 'text'}
          style={vscDarkPlus}
          customStyle={{
            background: 'transparent',
            padding: 0,
            margin: 0,
            fontSize: '0.8rem',
            lineHeight: '1.5',
            fontFamily: 'JetBrains Mono, monospace',
          }}
          wrapLongLines={false}
        >
          {value.replace(/\n$/, '')}
        </SyntaxHighlighter>
      </div>
    </div>
  );
};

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

export const CommentAvatar: React.FC<{ avatarUrl?: string | null; name?: string | null }> = ({
  avatarUrl,
  name,
}) => {
  const [imageError, setImageError] = useState(false);
  const initial = (name || 'S').charAt(0).toUpperCase();
  const safeAvatarUrl = isSafeHttpsUrl(avatarUrl) ? avatarUrl.trim() : null;

  if (safeAvatarUrl && !imageError) {
    return (
      <img
        src={safeAvatarUrl}
        alt={name || 'Author avatar'}
        onError={() => setImageError(true)}
        className="w-8 h-8 rounded-full object-cover ring-1 ring-white/10 flex-shrink-0"
      />
    );
  }

  return (
    <div
      className="w-8 h-8 rounded-full bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-white/10 flex items-center justify-center text-xs font-semibold text-zinc-700 dark:text-zinc-300 select-none flex-shrink-0"
      aria-label={name || 'User avatar'}
    >
      {initial}
    </div>
  );
};
