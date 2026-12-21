import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { HighlightColor } from '@sst/lecture-bridge';
import { AnnotationCollection, AnnotationItem } from './annotationsService';
import { StickyNote, Trash2, X } from 'lucide-react';

const COLORS: { id: HighlightColor; label: string; dotClass: string }[] = [
  { id: 'yellow', label: 'Yellow', dotClass: 'bg-amber-400' },
  { id: 'blue', label: 'Blue', dotClass: 'bg-blue-500' },
  { id: 'green', label: 'Green', dotClass: 'bg-emerald-500' },
  { id: 'pink', label: 'Pink', dotClass: 'bg-pink-500' },
];

interface SelectionToolbarProps {
  mode: 'create' | 'edit';
  selectedText: string;
  initialAnnotation?: AnnotationItem | null;
  collections?: AnnotationCollection[];
  anchorRect?: { top: number; left: number; width: number; height: number } | null;
  onMouseEnter?: () => void;
  onMouseLeave?: () => void;
  onInteract?: () => void;
  onCreate: (
    color: HighlightColor,
    note: string,
    extra?: { tags?: string[]; collection_id?: string | null }
  ) => void;
  onUpdate?: (
    annotationId: string,
    updates: { color: HighlightColor; note: string; tags: string[]; collection_id?: string | null }
  ) => void;
  onDelete?: (annotationId: string) => void;
  onClose: () => void;
}

export const SelectionToolbar: React.FC<SelectionToolbarProps> = ({
  mode,
  selectedText,
  initialAnnotation,
  collections,
  anchorRect,
  onMouseEnter,
  onMouseLeave,
  onInteract,
  onCreate,
  onUpdate,
  onDelete,
  onClose,
}) => {
  const [showNoteInput, setShowNoteInput] = useState(mode === 'edit');
  const [color, setColor] = useState<HighlightColor>(initialAnnotation?.color || 'yellow');
  const [note, setNote] = useState(initialAnnotation?.note || '');
  const [tagsText, setTagsText] = useState((initialAnnotation?.tags || []).join(', '));
  const [collectionId, setCollectionId] = useState<string>(initialAnnotation?.collection_id || '');

  useEffect(() => {
    setShowNoteInput(mode === 'edit');
    setColor(initialAnnotation?.color || 'yellow');
    setNote(initialAnnotation?.note || '');
    setTagsText((initialAnnotation?.tags || []).join(', '));
    setCollectionId(initialAnnotation?.collection_id || '');
  }, [mode, initialAnnotation]);

  const parsedTags = useMemo(
    () =>
      tagsText
        .split(',')
        .map((t) => t.trim().toLowerCase())
        .filter(Boolean),
    [tagsText]
  );

  const handleSubmit = useCallback(() => {
    if (mode === 'create') {
      const hasExtra = parsedTags.length > 0 || Boolean(collectionId);
      if (hasExtra) {
        onCreate(color, note, { tags: parsedTags, collection_id: collectionId || null });
      } else {
        onCreate(color, note);
      }
    } else if (initialAnnotation && onUpdate) {
      if (collections !== undefined) {
        onUpdate(initialAnnotation.id, {
          color,
          note,
          tags: parsedTags,
          collection_id: collectionId || null,
        });
      } else {
        onUpdate(initialAnnotation.id, { color, note, tags: parsedTags });
      }
    }
  }, [mode, parsedTags, collectionId, color, note, onCreate, initialAnnotation, onUpdate, collections]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      } else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && showNoteInput) {
        e.preventDefault();
        handleSubmit();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose, showNoteInput, handleSubmit]);

  const placement: 'above' | 'below' | null = anchorRect
    ? anchorRect.top < (mode === 'edit' ? 280 : 180)
      ? 'below'
      : 'above'
    : null;

  const floatingStyle: React.CSSProperties | undefined = anchorRect
    ? (() => {
        const vw = typeof window !== 'undefined' ? window.innerWidth : 1024;
        const left = Math.max(12, Math.min(vw - 432, anchorRect.left + anchorRect.width / 2 - 210));
        if (placement === 'below') {
          const vh = typeof window !== 'undefined' ? window.innerHeight : 768;
          const rawTop = Math.max(4, anchorRect.top + anchorRect.height);
          return {
            top: vh < 240 ? Math.max(4, rawTop) : Math.min(vh - 220, rawTop),
            left,
          };
        }
        return {
          bottom: Math.max(4, (typeof window !== 'undefined' ? window.innerHeight : 768) - anchorRect.top),
          left,
        };
      })()
    : undefined;

  return (
    <div
      role="dialog"
      aria-label={mode === 'create' ? 'Highlight selection toolbar' : 'Edit annotation'}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      onFocusCapture={onInteract}
      onMouseDown={onInteract}
      style={floatingStyle}
      className={
        anchorRect
          ? `fixed z-50 w-[min(92vw,420px)] ${placement === 'below' ? 'pt-2' : 'pb-2'}`
          : 'fixed bottom-6 left-1/2 -translate-x-1/2 z-50 w-[min(92vw,420px)]'
      }
    >
      <div className="rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-xl p-3 space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5" role="group" aria-label="Highlight colors">
          {COLORS.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-label={`Highlight ${c.label}`}
              title={`Highlight ${c.label}`}
              onClick={() => {
                onInteract?.();
                setColor(c.id);
                if (mode === 'create' && !showNoteInput) {
                  onCreate(c.id, '');
                }
              }}
              className={`w-6 h-6 rounded-full flex items-center justify-center border transition-transform ${
                color === c.id
                  ? 'border-[var(--text-primary)] scale-110'
                  : 'border-transparent hover:scale-105'
              }`}
            >
              <span className={`w-4 h-4 rounded-full ${c.dotClass}`} />
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1">
          {mode === 'create' && (
            <button
              type="button"
              onClick={() => {
                onInteract?.();
                setShowNoteInput((prev) => !prev);
              }}
              className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
            >
              <StickyNote className="w-3.5 h-3.5" />
              <span>Add note</span>
            </button>
          )}
          {mode === 'edit' && initialAnnotation && onDelete && (
            <button
              type="button"
              aria-label="Delete annotation"
              title="Delete highlight"
              onClick={() => onDelete(initialAnnotation.id)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs font-medium text-rose-500 hover:bg-rose-500/10 transition-colors"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete</span>
            </button>
          )}
          <button
            type="button"
            aria-label="Close annotation toolbar"
            onClick={onClose}
            className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <p className="text-[11px] text-[var(--text-muted)] line-clamp-2 border-l-2 border-[var(--accent-primary)] pl-2">
        &ldquo;{selectedText}&rdquo;
      </p>

      {showNoteInput && (
        <div className="space-y-2 pt-1">
          <textarea
            aria-label="Personal annotation note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={2}
            placeholder="Write a personal annotation note..."
            className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-primary)]"
          />
          <input
            aria-label="Annotation tags"
            type="text"
            value={tagsText}
            onChange={(e) => setTagsText(e.target.value)}
            placeholder="Tags (comma-separated, e.g. exam, dijkstra)"
            className="w-full h-8 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-primary)]"
          />
          {collections && collections.length > 0 && (
            <select
              aria-label="Annotation collection"
              value={collectionId}
              onChange={(e) => setCollectionId(e.target.value)}
              className="w-full h-8 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
            >
              <option value="">No collection</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] text-[var(--text-muted)]">Ctrl+Enter to save</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="px-2.5 py-1 rounded text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSubmit}
                className="px-3 py-1 rounded bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-xs font-medium"
              >
                {mode === 'create' ? 'Save Highlight' : 'Save Changes'}
              </button>
            </div>
          </div>
        </div>
      )}
      </div>
    </div>
  );
};
