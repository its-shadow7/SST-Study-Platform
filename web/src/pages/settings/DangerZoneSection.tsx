import React, { useRef, useState } from 'react';
import { toast } from 'sonner';
import { AlertTriangle, Trash2, X } from 'lucide-react';
import { useDialogFocusTrap } from '@/shared/hooks/useDialogFocusTrap';

interface DangerZoneSectionProps {
  userEmail: string;
  onDeleteAccount: () => Promise<void>;
  onDeleted: () => void;
}

export const DangerZoneSection: React.FC<DangerZoneSectionProps> = ({
  userEmail,
  onDeleteAccount,
  onDeleted,
}) => {
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const deleteDialogRef = useRef<HTMLDivElement | null>(null);

  useDialogFocusTrap({
    isOpen: showDeleteModal,
    onClose: () => setShowDeleteModal(false),
    disabled: isDeleting,
    containerRef: deleteDialogRef,
  });

  const handleDeleteAccount = async () => {
    setIsDeleting(true);
    try {
      await onDeleteAccount();
      setShowDeleteModal(false);
      onDeleted();
      toast.success('Account and session data removed successfully');
    } catch (err: any) {
      toast.error(`Account deletion failed: ${err?.message || 'Error'}`);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <div className="p-6 rounded-2xl border border-rose-500/20 bg-rose-500/[0.02] flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm dark:shadow-none">
        <div>
          <h3 className="text-sm font-semibold text-rose-600 dark:text-rose-400 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4" />
            <span>Delete Account &amp; Student Data</span>
          </h3>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1 max-w-md">
            Permanently delete your profile record, refresh session tokens, and saved bookmarks from MongoDB Atlas.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowDeleteModal(true)}
          className="self-start sm:self-auto flex items-center gap-2 px-4 py-2 rounded-xl border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 text-xs font-semibold text-rose-700 dark:text-rose-300 transition-colors"
        >
          <Trash2 className="w-4 h-4" />
          <span>Delete Account</span>
        </button>
      </div>

      {showDeleteModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-account-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => !isDeleting && setShowDeleteModal(false)}
          />
          <div
            ref={deleteDialogRef}
            className="relative w-full max-w-md rounded-2xl border border-rose-500/30 bg-white dark:bg-[#0d0d10] p-6 shadow-2xl space-y-4 z-10"
          >
            <div className="flex items-center justify-between">
              <div
                id="delete-account-modal-title"
                className="flex items-center gap-2 text-rose-600 dark:text-rose-400 font-semibold text-sm"
              >
                <AlertTriangle className="w-5 h-5" />
                <span>Confirm Account Deletion</span>
              </div>
              <button
                type="button"
                aria-label="Close confirmation dialog"
                disabled={isDeleting}
                onClick={() => setShowDeleteModal(false)}
                className="p-1.5 rounded text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300 disabled:opacity-50"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <p className="text-xs text-zinc-600 dark:text-zinc-300 leading-relaxed">
              Are you sure you want to permanently delete your account (<strong>{userEmail}</strong>)?
              All bookmarked lectures and session keys will be purged from MongoDB Atlas. This action cannot be undone.
            </p>

            <div className="flex items-center justify-end gap-3 pt-3">
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => setShowDeleteModal(false)}
                className="px-3.5 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 text-xs text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/5 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleDeleteAccount()}
                disabled={isDeleting}
                className="px-4 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-xs font-semibold text-white disabled:opacity-50"
              >
                {isDeleting ? 'Deleting...' : 'Yes, Delete My Account'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
};
