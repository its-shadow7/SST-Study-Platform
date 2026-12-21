import React from 'react';
import {
  Fingerprint,
  GraduationCap,
  Layers,
  Mail,
  ShieldCheck,
  User as UserIcon,
} from 'lucide-react';
import { RoleBadge } from '@/components/RoleBadge';
import { User } from '@/types/note';

interface AccountInfoCardProps {
  user: User;
  totalTerms: number;
}

export const AccountInfoCard: React.FC<AccountInfoCardProps> = ({ user, totalTerms }) => (
  <div className="p-6 rounded-2xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.02] shadow-sm dark:shadow-none space-y-5">
    <h2 className="text-sm font-semibold tracking-wider uppercase text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
      <GraduationCap className="w-4 h-4 text-blue-600 dark:text-blue-400" />
      <span>Academic &amp; Session Information</span>
    </h2>

    <div className="space-y-4 text-xs divide-y divide-zinc-100 dark:divide-white/[0.04]">
      <div className="flex items-center justify-between pt-2">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <UserIcon className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Username &amp; Role</span>
        </span>
        <div className="flex items-center gap-2">
          <span className="font-mono text-zinc-900 dark:text-zinc-100 font-medium">
            @{user.username}
          </span>
          <RoleBadge role={user.role} size="sm" />
        </div>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <UserIcon className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Display Name</span>
        </span>
        <span className="font-medium text-zinc-900 dark:text-zinc-100">{user.display_name}</span>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <Mail className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Institutional Email</span>
        </span>
        <span className="font-mono text-zinc-800 dark:text-zinc-200">{user.email}</span>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <GraduationCap className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Academic Standing</span>
        </span>
        <span className="font-medium text-blue-600 dark:text-blue-400">
          Year {user.year_of_study || 4} Student
          {user.batch_year ? ` (Batch '${String(user.batch_year).slice(2)})` : ''}
        </span>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <Layers className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Current Active Term</span>
        </span>
        <span className="font-mono text-emerald-600 dark:text-emerald-400 font-semibold">
          Term {user.active_term || 1}
        </span>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <Layers className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Unlocked Curriculum</span>
        </span>
        <span className="font-mono text-zinc-800 dark:text-zinc-300">
          Terms 1–{user.max_allowed_term || totalTerms}
        </span>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <Fingerprint className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-500" />
          <span>Internal Student ID</span>
        </span>
        <span
          className="font-mono text-[11px] text-zinc-500 dark:text-zinc-400 truncate max-w-[200px]"
          title={user.user_id}
        >
          {user.user_id}
        </span>
      </div>

      <div className="flex items-center justify-between pt-3">
        <span className="text-zinc-500 dark:text-zinc-400 flex items-center gap-2">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-500 dark:text-emerald-400" />
          <span>Verification Status</span>
        </span>
        <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-medium">
          Verified Scaler Student
        </span>
      </div>
    </div>
  </div>
);
