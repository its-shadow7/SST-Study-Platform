import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { useTheme } from '@/context/ThemeContext';
import { useCurriculumConfig } from '@/services/curriculumService';
import { LogOut, Monitor, Moon, Settings as SettingsIcon, Sun } from 'lucide-react';
import { toast } from 'sonner';
import { RoleBadge } from '@/components/RoleBadge';
import { ProfileSettingsForm } from './settings/ProfileSettingsForm';
import { AccountInfoCard } from './settings/AccountInfoCard';
import { DangerZoneSection } from './settings/DangerZoneSection';

export const SettingsPage: React.FC = () => {
  const { user, logout, deleteAccount, updateProfile } = useAuth();
  const { theme, resolvedTheme, setTheme } = useTheme();
  const { total_terms: totalTerms, terms_per_year: termsPerYear } = useCurriculumConfig();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate('/login');
    toast.info('Signed out of SST Study Platform');
  };

  if (!user) {
    return (
      <div className="min-h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 py-16 px-4 text-center space-y-4 transition-colors">
        <p className="text-zinc-500 dark:text-zinc-400 text-sm">
          Please sign in to view your settings.
        </p>
        <button
          type="button"
          onClick={() => navigate('/login')}
          className="px-4 py-2 rounded-lg bg-blue-600 text-xs text-white"
        >
          Sign In
        </button>
      </div>
    );
  }

  return (
    <div className="min-h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 py-5 px-3 sm:px-5 max-w-4xl mx-auto space-y-5 transition-colors">
      {/* Header */}
      <div className="border-b border-zinc-200 dark:border-white/[0.08] pb-6">
        <div className="flex items-center gap-2.5 mb-2">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-blue-500/20 bg-blue-500/10 text-xs font-medium text-blue-600 dark:text-blue-400">
            <SettingsIcon className="w-3.5 h-3.5" />
            <span>Student Account</span>
          </div>
          <RoleBadge role={user.role} size="md" />
        </div>
        <h1 className="text-3xl font-bold tracking-tight text-zinc-900 dark:text-zinc-100">
          Account &amp; Profile Settings
        </h1>
        <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1">
          Customize your public handle for discussion forums, choose your current active term, and manage platform preferences.
        </p>
      </div>

      {/* 1. Appearance & Theme Selection Card */}
      <div className="p-6 rounded-2xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.02] shadow-sm dark:shadow-none space-y-4">
        <div className="flex items-center gap-2.5 border-b border-zinc-200 dark:border-white/[0.06] pb-4">
          <div className="w-8 h-8 rounded-lg bg-blue-500/10 border border-blue-500/20 flex items-center justify-center text-blue-600 dark:text-blue-400">
            {resolvedTheme === 'dark' ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
          </div>
          <div>
            <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
              Interface Appearance
            </h2>
            <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
              Select your preferred display theme for study sessions and note reading.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
          <button
            type="button"
            aria-pressed={theme === 'light'}
            onClick={() => setTheme('light')}
            className={`p-3.5 rounded-xl border flex flex-col items-center gap-2.5 text-center transition-all ${
              theme === 'light'
                ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-500/10 text-blue-700 dark:text-blue-400 ring-1 ring-blue-500 font-medium shadow-sm'
                : 'border-zinc-200 dark:border-white/10 bg-zinc-50/60 dark:bg-zinc-900/40 text-zinc-700 dark:text-zinc-400 hover:border-zinc-300 dark:hover:border-white/20 hover:bg-zinc-100 dark:hover:bg-zinc-900'
            }`}
          >
            <Sun
              className={`w-5 h-5 ${theme === 'light' ? 'text-blue-600 dark:text-blue-400' : 'text-zinc-400'}`}
            />
            <div className="text-xs">
              <span className="block font-semibold">Light Mode</span>
              <span className="text-[10px] text-zinc-500 dark:text-zinc-400">
                High clarity daytime
              </span>
            </div>
          </button>

          <button
            type="button"
            aria-pressed={theme === 'dark'}
            onClick={() => setTheme('dark')}
            className={`p-3.5 rounded-xl border flex flex-col items-center gap-2.5 text-center transition-all ${
              theme === 'dark'
                ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-500/10 text-blue-700 dark:text-blue-400 ring-1 ring-blue-500 font-medium shadow-sm'
                : 'border-zinc-200 dark:border-white/10 bg-zinc-50/60 dark:bg-zinc-900/40 text-zinc-700 dark:text-zinc-400 hover:border-zinc-300 dark:hover:border-white/20 hover:bg-zinc-100 dark:hover:bg-zinc-900'
            }`}
          >
            <Moon
              className={`w-5 h-5 ${theme === 'dark' ? 'text-blue-600 dark:text-blue-400' : 'text-zinc-400'}`}
            />
            <div className="text-xs">
              <span className="block font-semibold">Dark Mode</span>
              <span className="text-[10px] text-zinc-500 dark:text-zinc-400">
                OLED slate contrast
              </span>
            </div>
          </button>

          <button
            type="button"
            aria-pressed={theme === 'system'}
            onClick={() => setTheme('system')}
            className={`p-3.5 rounded-xl border flex flex-col items-center gap-2.5 text-center transition-all ${
              theme === 'system'
                ? 'border-blue-500 bg-blue-50/50 dark:bg-blue-500/10 text-blue-700 dark:text-blue-400 ring-1 ring-blue-500 font-medium shadow-sm'
                : 'border-zinc-200 dark:border-white/10 bg-zinc-50/60 dark:bg-zinc-900/40 text-zinc-700 dark:text-zinc-400 hover:border-zinc-300 dark:hover:border-white/20 hover:bg-zinc-100 dark:hover:bg-zinc-900'
            }`}
          >
            <Monitor
              className={`w-5 h-5 ${theme === 'system' ? 'text-blue-600 dark:text-blue-400' : 'text-zinc-400'}`}
            />
            <div className="text-xs">
              <span className="block font-semibold">System Default</span>
              <span className="text-[10px] text-zinc-500 dark:text-zinc-400">
                Matches device theme
              </span>
            </div>
          </button>
        </div>
      </div>

      <ProfileSettingsForm
        user={user}
        totalTerms={totalTerms}
        termsPerYear={termsPerYear}
        onUpdateProfile={updateProfile}
      />

      <AccountInfoCard user={user} totalTerms={totalTerms} />

      {/* 4. Session Management Card */}
      <div className="p-6 rounded-2xl border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.02] shadow-sm dark:shadow-none flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-200">Sign Out</h3>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
            End your active JWT session on this device.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void handleLogout()}
          className="flex items-center gap-2 px-4 py-2 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 hover:bg-zinc-100 dark:hover:bg-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-200 transition-colors shadow-sm dark:shadow-none"
        >
          <LogOut className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
          <span>Sign Out</span>
        </button>
      </div>

      <DangerZoneSection
        userEmail={user.email}
        onDeleteAccount={deleteAccount}
        onDeleted={() => navigate('/login')}
      />
    </div>
  );
};
export default SettingsPage;
