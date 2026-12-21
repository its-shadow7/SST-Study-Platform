import React from 'react';
import { Loader2, Send } from 'lucide-react';
import { CommentAvatar } from './CommentMedia';

interface CommentFormProps {
  user: { username?: string | null; display_name?: string; avatar_url?: string | null } | null;
  value: string;
  isSubmitting: boolean;
  onChange: (value: string) => void;
  onSubmit: (e?: React.FormEvent) => void;
}

export const CommentForm: React.FC<CommentFormProps> = ({
  user,
  value,
  isSubmitting,
  onChange,
  onSubmit,
}) => {
  if (!user) {
    return (
      <div className="p-4 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50/50 dark:bg-transparent text-center text-sm text-zinc-500 dark:text-zinc-400">
        Sign in with your SST account to participate in the discussion.
      </div>
    );
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      onSubmit();
    }
  };

  return (
    <form onSubmit={onSubmit} className="space-y-2">
      <div className="rounded-xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-transparent p-3 focus-within:border-zinc-400 dark:focus-within:border-white/20 shadow-sm dark:shadow-none transition-colors">
        <div className="flex items-start gap-3">
          <CommentAvatar avatarUrl={user.avatar_url} name={user.username || user.display_name} />
          <textarea
            aria-label="Write a comment"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Leave a comment... (Markdown supported, Ctrl+Enter to post)"
            rows={2}
            maxLength={1000}
            disabled={isSubmitting}
            className="w-full bg-transparent text-sm text-zinc-800 dark:text-zinc-200 placeholder:text-zinc-400 dark:placeholder:text-zinc-500 resize-none outline-none focus:ring-0 leading-relaxed min-h-[64px]"
          />
        </div>

        <div className="flex items-center justify-between pt-2.5 mt-2 border-t border-zinc-100 dark:border-white/5 text-xs">
          <span className="text-[11px] font-mono text-zinc-500 dark:text-zinc-400">
            {value.length} / 1000
          </span>

          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={isSubmitting || !value.trim()}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-zinc-100 hover:bg-zinc-200 dark:bg-transparent dark:hover:bg-white/5 active:scale-95 text-xs font-medium text-zinc-800 dark:text-zinc-200 disabled:opacity-40 disabled:cursor-not-allowed transition-all"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Posting...</span>
                </>
              ) : (
                <>
                  <Send className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
                  <span>Post</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </form>
  );
};
