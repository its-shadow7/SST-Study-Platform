import React from 'react';
import { Skeleton } from '@/shared/ui/Skeleton';

export const NoteSkeleton: React.FC = () => {
  return (
    <div className="w-full max-w-reader mx-auto space-y-8 py-4">
      {/* Badges Shimmer */}
      <div className="flex items-center gap-2.5">
        <Skeleton className="h-5 w-16" rounded="full" />
        <Skeleton className="h-5 w-20" rounded="full" />
        <Skeleton className="h-5 w-28" rounded="full" />
      </div>

      {/* Main Title Shimmer */}
      <div className="space-y-3">
        <Skeleton className="h-9 w-4/5" />
        <Skeleton className="h-9 w-2/3" />
      </div>

      {/* Summary Box Shimmer */}
      <div className="p-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/60 space-y-2.5">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-3/4" />
      </div>

      {/* Action Buttons Shimmer */}
      <div className="flex items-center gap-3 pt-2 border-b border-[var(--border-subtle)] pb-6">
        <Skeleton className="h-8 w-28" />
        <Skeleton className="h-8 w-24" />
      </div>

      {/* Body Section 1 */}
      <div className="space-y-4 pt-2">
        <Skeleton className="h-7 w-1/2" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
        <Skeleton className="h-4 w-4/5" />
      </div>

      {/* Code Block Shimmer */}
      <Skeleton className="h-48 w-full border border-[var(--border-subtle)]" rounded="lg" />

      {/* Body Section 2 */}
      <div className="space-y-4">
        <Skeleton className="h-7 w-2/5" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-3/4" />
      </div>
    </div>
  );
};
