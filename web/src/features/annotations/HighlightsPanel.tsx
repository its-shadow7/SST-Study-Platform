import React from 'react';
import { AnnotationItem } from './annotationsService';
import { Badge } from '@/shared/ui';
import { AlertTriangle, Edit2, Highlighter, RotateCcw, Trash2 } from 'lucide-react';

interface HighlightsPanelProps {
  annotations: AnnotationItem[];
  detachedIds?: Set<string>;
  error?: string | null;
  onRetry?: () => void;
  onJump: (annotation: AnnotationItem) => void;
  onEdit: (annotation: AnnotationItem) => void;
  onDelete: (annotationId: string) => void;
}

const colorStripe: Record<AnnotationItem['color'], string> = {
  yellow: 'border-l-amber-400',
  blue: 'border-l-blue-500',
  green: 'border-l-emerald-500',
  pink: 'border-l-pink-500',
};

export const HighlightsPanel: React.FC<HighlightsPanelProps> = ({
  annotations,
  detachedIds,
  error,
  onRetry,
  onJump,
  onEdit,
  onDelete,
}) => {
  if (error && annotations.length === 0) {
    return (
      <div role="alert" className="py-10 px-4 text-center space-y-2.5">
        <AlertTriangle className="w-5 h-5 mx-auto text-rose-500" />
        <p className="text-xs font-medium text-[var(--text-primary)]">{error}</p>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md border border-[var(--border-subtle)] text-[11px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
          >
            <RotateCcw className="w-3 h-3" />
            <span>Retry</span>
          </button>
        )}
      </div>
    );
  }

  if (annotations.length === 0) {
    return (
      <div className="py-10 px-4 text-center space-y-2">
        <Highlighter className="w-5 h-5 mx-auto text-[var(--text-muted)]" />
        <p className="text-xs font-medium text-[var(--text-primary)]">No highlights yet</p>
        <p className="text-[11px] text-[var(--text-muted)] leading-relaxed">
          Select any passage in the lecture to highlight it and attach a personal note.
        </p>
      </div>
    );
  }

  return (
    <div className="p-3 space-y-2.5">
      {annotations.map((ann) => {
        const isDetached = ann.status === 'detached' || Boolean(detachedIds?.has(ann.id));
        return (
          <div
            key={ann.id}
            className={`rounded-md border border-[var(--border-subtle)] border-l-2 ${colorStripe[ann.color]} bg-[var(--bg-canvas)] p-2.5 space-y-1.5`}
          >
            <button
              type="button"
              onClick={() => onJump(ann)}
              className="text-left w-full text-xs text-[var(--text-primary)] hover:text-[var(--accent-primary)] transition-colors line-clamp-3"
            >
              &ldquo;{ann.selected_text}&rdquo;
            </button>

            {ann.note && (
              <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap">
                {ann.note}
              </p>
            )}

            <div className="flex items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-1">
                {isDetached && <Badge tone="warning">Detached</Badge>}
                {ann.tags.map((t) => (
                  <Badge key={t}>#{t}</Badge>
                ))}
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  aria-label={`Edit annotation ${ann.id}`}
                  onClick={() => onEdit(ann)}
                  className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
                >
                  <Edit2 className="w-3 h-3" />
                </button>
                <button
                  type="button"
                  aria-label={`Delete annotation ${ann.id}`}
                  onClick={() => onDelete(ann.id)}
                  className="p-1.5 rounded text-[var(--text-muted)] hover:text-rose-500 hover:bg-rose-500/10"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
};
