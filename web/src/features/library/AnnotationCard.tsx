import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import {
  AnnotationCollection,
  AnnotationItem,
  HighlightColor,
  updateAnnotation,
} from '@/features/annotations/annotationsService';
import { Badge, Button, Card } from '@/shared/ui';
import { ArrowRight, Edit2, Trash2 } from 'lucide-react';

const COLOR_STRIPE: Record<HighlightColor, string> = {
  yellow: 'border-l-amber-400',
  blue: 'border-l-blue-500',
  green: 'border-l-emerald-500',
  pink: 'border-l-pink-500',
};

function buildJumpUrl(ann: AnnotationItem, note?: NoteIndexItem): string {
  if (note) {
    const termSlug = note.term.toLowerCase().replace(/\s+/g, '-');
    const subjectSlug = (note.subject_code || 'general').toLowerCase();
    return `/term/${termSlug}/${subjectSlug}/${note.note_id}?annotationId=${encodeURIComponent(ann.id)}`;
  }
  return `/read/${encodeURIComponent(ann.lecture_id)}?annotationId=${encodeURIComponent(ann.id)}`;
}

interface AnnotationCardProps {
  annotation: AnnotationItem;
  noteMeta?: NoteIndexItem;
  collections: AnnotationCollection[];
  collectionMap: Map<string, string>;
  isEditing: boolean;
  onStartEdit: (ann: AnnotationItem) => void;
  onCancelEdit: () => void;
  onUpdate: (id: string, updates: Parameters<typeof updateAnnotation>[1]) => void;
  onRequestDelete: (ann: AnnotationItem) => void;
}

export const AnnotationCard: React.FC<AnnotationCardProps> = ({
  annotation: ann,
  noteMeta,
  collections,
  collectionMap,
  isEditing,
  onStartEdit,
  onCancelEdit,
  onUpdate,
  onRequestDelete,
}) => {
  const [editColor, setEditColor] = useState<HighlightColor>(ann.color);
  const [editNote, setEditNote] = useState(ann.note);
  const [editTags, setEditTags] = useState(ann.tags.join(', '));

  useEffect(() => {
    if (isEditing) {
      setEditColor(ann.color);
      setEditNote(ann.note);
      setEditTags(ann.tags.join(', '));
    }
  }, [isEditing, ann.color, ann.note, ann.tags]);

  const jumpUrl = buildJumpUrl(ann, noteMeta);

  return (
    <Card className={`border-l-4 ${COLOR_STRIPE[ann.color]} space-y-2.5`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="accent">{noteMeta?.subject_code || 'Lecture'}</Badge>
          <span className="text-xs font-medium text-[var(--text-primary)]">
            {noteMeta?.topic_title || ann.lecture_id}
          </span>
          {ann.status === 'detached' && <Badge tone="warning">Detached</Badge>}
          {ann.collection_id && collectionMap.get(ann.collection_id) && (
            <Badge>{collectionMap.get(ann.collection_id)}</Badge>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <select
            aria-label={`Assign collection for ${ann.id}`}
            value={ann.collection_id || ''}
            onChange={(e) =>
              onUpdate(ann.id, { collection_id: e.target.value || null })
            }
            className="h-7 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[11px] text-[var(--text-secondary)]"
          >
            <option value="">No Collection</option>
            {collections.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            aria-label={`Edit ${ann.id}`}
            onClick={() => onStartEdit(ann)}
            className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
          >
            <Edit2 className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            aria-label={`Delete ${ann.id}`}
            onClick={() => onRequestDelete(ann)}
            className="p-1.5 rounded text-[var(--text-muted)] hover:text-rose-500 hover:bg-rose-500/10"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <blockquote className="text-xs text-[var(--text-primary)] bg-[var(--bg-subtle)]/50 px-3 py-2 rounded border border-[var(--border-subtle)]">
        &ldquo;{ann.selected_text}&rdquo;
      </blockquote>

      {isEditing ? (
        <div className="space-y-2 pt-1">
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-[var(--text-muted)]">Color:</span>
            {(['yellow', 'blue', 'green', 'pink'] as HighlightColor[]).map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={editColor === c}
                onClick={() => setEditColor(c)}
                className={`px-2 py-0.5 rounded text-[11px] border ${
                  editColor === c
                    ? 'border-[var(--accent-primary)] font-semibold'
                    : 'border-[var(--border-subtle)]'
                }`}
              >
                {c}
              </button>
            ))}
          </div>
          <label htmlFor={`library-edit-note-${ann.id}`} className="sr-only">
            Personal note
          </label>
          <textarea
            id={`library-edit-note-${ann.id}`}
            value={editNote}
            onChange={(e) => setEditNote(e.target.value)}
            rows={2}
            placeholder="Personal note..."
            className="w-full rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
          />
          <label htmlFor={`library-edit-tags-${ann.id}`} className="sr-only">
            Tags (comma-separated)
          </label>
          <input
            id={`library-edit-tags-${ann.id}`}
            type="text"
            value={editTags}
            onChange={(e) => setEditTags(e.target.value)}
            placeholder="Tags (comma-separated)"
            className="w-full h-8 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 text-xs text-[var(--text-primary)]"
          />
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={onCancelEdit}>
              Cancel
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={() =>
                onUpdate(ann.id, {
                  color: editColor,
                  note: editNote,
                  tags: editTags
                    .split(',')
                    .map((t) => t.trim().toLowerCase())
                    .filter(Boolean),
                })
              }
            >
              Save
            </Button>
          </div>
        </div>
      ) : (
        <>
          {ann.note && (
            <p className="text-xs text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed">
              {ann.note}
            </p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex flex-wrap items-center gap-1">
              {ann.tags.map((t) => (
                <Badge key={t}>#{t}</Badge>
              ))}
            </div>
            <Link
              to={jumpUrl}
              className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-primary)] hover:underline"
            >
              <span>Jump to passage</span>
              <ArrowRight className="w-3 h-3" />
            </Link>
          </div>
        </>
      )}
    </Card>
  );
};
