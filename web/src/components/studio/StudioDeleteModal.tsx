import React, { useRef } from 'react';
import { AlertCircle } from 'lucide-react';
import { useDialogFocusTrap } from '@/shared/hooks/useDialogFocusTrap';

interface StudioDeleteModalProps {
  isOpen: boolean;
  noteId: string;
  onCancel: () => void;
  onConfirm: () => void;
}

export const StudioDeleteModal: React.FC<StudioDeleteModalProps> = ({
  isOpen,
  noteId,
  onCancel,
  onConfirm,
}) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useDialogFocusTrap({
    isOpen,
    onClose: onCancel,
    containerRef: dialogRef,
  });

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="studio-delete-modal-title"
      className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onCancel();
        }
      }}
    >
      <div
        ref={dialogRef}
        className="bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/10 rounded-xl p-6 max-w-md w-full space-y-4 shadow-xl"
      >
        <div className="w-10 h-10 rounded-xl bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 flex items-center justify-center">
          <AlertCircle className="w-5 h-5" />
        </div>
        <div>
          <h3
            id="studio-delete-modal-title"
            className="text-base font-bold text-zinc-900 dark:text-zinc-100"
          >
            Delete Lecture Note?
          </h3>
          <p className="text-xs text-zinc-600 dark:text-zinc-400 mt-1 leading-relaxed">
            Are you sure you want to permanently delete{' '}
            <strong className="font-mono text-zinc-900 dark:text-zinc-100">{noteId}</strong> from MongoDB Atlas? This action cannot be undone.
          </p>
        </div>
        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onCancel}
            className="px-3.5 py-1.5 rounded-lg text-xs font-medium border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.03] hover:bg-zinc-100 dark:hover:bg-white/[0.08] text-zinc-700 dark:text-zinc-300 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-red-600 hover:bg-red-700 text-white transition-colors"
          >
            Delete Note
          </button>
        </div>
      </div>
    </div>
  );
};
