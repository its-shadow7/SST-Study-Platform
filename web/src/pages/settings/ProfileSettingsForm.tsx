import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { AtSign, FileText, Image as ImageIcon, Layers, Save, User as UserIcon } from 'lucide-react';
import { isSafeHttpsUrl } from '@/shared/lib/url';
import { RoleBadge } from '@/components/RoleBadge';
import { User } from '@/types/note';

interface ProfileSettingsFormProps {
  user: User;
  totalTerms: number;
  termsPerYear: number;
  onUpdateProfile: (data: {
    username: string;
    active_term: number;
    avatar_url: string | null;
    bio: string | null;
  }) => Promise<unknown>;
}

export const ProfileSettingsForm: React.FC<ProfileSettingsFormProps> = ({
  user,
  totalTerms,
  termsPerYear,
  onUpdateProfile,
}) => {
  const [username, setUsername] = useState(user.username || '');
  const [activeTerm, setActiveTerm] = useState<number>(user.active_term || 1);
  const [avatarUrl, setAvatarUrl] = useState(user.avatar_url || '');
  const [bio, setBio] = useState(user.bio || '');
  const [isSaving, setIsSaving] = useState(false);
  const [avatarLoadError, setAvatarLoadError] = useState(false);

  useEffect(() => {
    setUsername(user.username || '');
    setActiveTerm(user.active_term || 1);
    setAvatarUrl(user.avatar_url || '');
    setBio(user.bio || '');
    setAvatarLoadError(false);
  }, [user.user_id]);

  const hasChanges =
    username !== (user.username || '') ||
    activeTerm !== (user.active_term || 1) ||
    avatarUrl !== (user.avatar_url || '') ||
    bio !== (user.bio || '');

  const initials = (user.display_name || user.email)
    .split(' ')
    .map((n) => n[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();

  const maxAllowed =
    user.role === 'admin' || user.role === 'moderator' || user.is_special
      ? totalTerms
      : (user.max_allowed_term ?? totalTerms);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();

    const trimmedUsername = username.trim().toLowerCase();
    if (trimmedUsername.length < 3 || trimmedUsername.length > 30) {
      toast.error('Username must be between 3 and 30 characters');
      return;
    }
    if (!/^[a-zA-Z0-9_]+$/.test(trimmedUsername)) {
      toast.error('Username can only contain letters, numbers, and underscores');
      return;
    }

    if (activeTerm < 1 || activeTerm > maxAllowed) {
      toast.error(`Active term must be between 1 and ${maxAllowed}`);
      return;
    }

    setIsSaving(true);
    try {
      await onUpdateProfile({
        username: trimmedUsername,
        active_term: activeTerm,
        avatar_url: avatarUrl.trim() || null,
        bio: bio.trim() || null,
      });
      toast.success('Profile settings updated successfully');
    } catch (err: any) {
      const msg = err.message || err.detail || 'Failed to update profile';
      toast.error(msg);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <form
      onSubmit={handleSaveProfile}
      className="p-6 rounded-2xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.02] shadow-sm dark:shadow-none space-y-6"
    >
      <div className="flex items-center justify-between border-b border-zinc-200 dark:border-white/[0.06] pb-4">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-blue-500/10 border border-blue-500/20 flex items-center justify-center text-blue-600 dark:text-blue-400">
            <UserIcon className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
              Public Student Profile
            </h2>
            <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
              Visible across discussion threads, comments, and study peer groups.
            </p>
          </div>
        </div>

        {hasChanges && (
          <span className="text-[11px] text-amber-600 dark:text-amber-400 bg-amber-500/10 px-2 py-0.5 rounded border border-amber-500/20 font-mono">
            Unsaved Changes
          </span>
        )}
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center gap-5">
        <div className="relative w-16 h-16 rounded-2xl overflow-hidden bg-gradient-to-br from-blue-600 to-indigo-800 border border-zinc-200 dark:border-white/20 flex items-center justify-center shrink-0 shadow-lg">
          {isSafeHttpsUrl(avatarUrl) && !avatarLoadError ? (
            <img
              src={avatarUrl.trim()}
              alt={user.display_name}
              onError={() => setAvatarLoadError(true)}
              className="w-full h-full object-cover"
            />
          ) : (
            <span className="text-lg font-bold text-white tracking-wider font-mono">
              {initials}
            </span>
          )}
        </div>

        <div className="flex-1 space-y-1.5">
          <label
            htmlFor="settings-avatar-url"
            className="text-xs font-medium text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5"
          >
            <ImageIcon className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
            <span>Avatar Image URL</span>
          </label>
          <input
            id="settings-avatar-url"
            type="url"
            value={avatarUrl}
            onChange={(e) => {
              setAvatarUrl(e.target.value);
              setAvatarLoadError(false);
            }}
            placeholder="https://example.com/your-avatar.png (Optional)"
            className="w-full bg-zinc-50 dark:bg-zinc-900 border border-zinc-200 dark:border-white/10 rounded-lg px-3 py-2 text-xs text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 dark:placeholder-zinc-500 focus:outline-none focus:border-blue-500 transition-colors shadow-sm dark:shadow-none"
          />
          <p className="text-[11px] text-zinc-500">
            Leave blank to use your default Scaler account initials or Google profile avatar.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label
              htmlFor="settings-username"
              className="text-xs font-medium text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5"
            >
              <AtSign className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
              <span>Public Handle / Username</span>
            </label>
            <RoleBadge role={user.role} size="sm" />
          </div>
          <div className="relative flex items-center">
            <span className="absolute left-3 text-xs text-zinc-400 dark:text-zinc-500 font-mono select-none">
              @
            </span>
            <input
              id="settings-username"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              maxLength={30}
              required
              placeholder="username"
              className="w-full bg-zinc-50 dark:bg-zinc-900 border border-zinc-200 dark:border-white/10 rounded-lg pl-7 pr-3 py-2 text-xs font-mono text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 dark:placeholder-zinc-500 focus:outline-none focus:border-blue-500 transition-colors shadow-sm dark:shadow-none"
            />
          </div>
          <p className="text-[11px] text-zinc-500">
            Unique handle for comments &amp; discussions (letters, numbers, underscores only).
          </p>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="settings-active-term"
            className="text-xs font-medium text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5"
          >
            <Layers className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
            <span>Active Curriculum Term</span>
          </label>
          <select
            id="settings-active-term"
            value={activeTerm}
            onChange={(e) => setActiveTerm(parseInt(e.target.value, 10))}
            className="w-full bg-zinc-50 dark:bg-zinc-900 border border-zinc-200 dark:border-white/10 rounded-lg px-3 py-2 text-xs text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-blue-500 transition-colors cursor-pointer shadow-sm dark:shadow-none"
          >
            {Array.from({ length: totalTerms }, (_, i) => i + 1).map((t) => {
              const year = Math.ceil(t / termsPerYear);
              const locked = t > maxAllowed;
              return (
                <option
                  key={t}
                  value={t}
                  disabled={locked}
                  className="bg-white dark:bg-zinc-900 text-zinc-900 dark:text-zinc-100"
                >
                  Term {t} (Year {year} Curriculum){locked ? ' (Locked)' : ''}
                </option>
              );
            })}
          </select>
          <p className="text-[11px] text-zinc-500">
            Sets your primary curriculum landing term (Terms 1–{totalTerms}).
          </p>
        </div>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <label
            htmlFor="settings-bio"
            className="text-xs font-medium text-zinc-700 dark:text-zinc-300 flex items-center gap-1.5"
          >
            <FileText className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
            <span>Student Bio</span>
          </label>
          <span className="text-[11px] text-zinc-500 font-mono">{bio.length}/300</span>
        </div>
        <textarea
          id="settings-bio"
          value={bio}
          onChange={(e) => setBio(e.target.value.slice(0, 300))}
          rows={3}
          placeholder="Tell fellow students about your interests, study group focus, or domain (e.g. Systems & ML)..."
          className="w-full bg-zinc-50 dark:bg-zinc-900 border border-zinc-200 dark:border-white/10 rounded-lg p-3 text-xs text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 dark:placeholder-zinc-500 focus:outline-none focus:border-blue-500 transition-colors resize-none leading-relaxed shadow-sm dark:shadow-none"
        />
      </div>

      <div className="pt-2 flex items-center justify-end">
        <button
          type="submit"
          disabled={isSaving || !hasChanges}
          className="flex items-center gap-2 px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-all disabled:opacity-40 disabled:hover:bg-blue-600 shadow-lg shadow-blue-600/20"
        >
          <Save className="w-4 h-4" />
          <span>{isSaving ? 'Saving Changes...' : 'Save Profile Changes'}</span>
        </button>
      </div>
    </form>
  );
};
