import React, { useState } from 'react';
import { AnnotationCollection } from '@/features/annotations/annotationsService';
import { Button, Card, EmptyState, Skeleton } from '@/shared/ui';
import { AlertTriangle, FolderOpen, Plus, RotateCcw, Trash2 } from 'lucide-react';

interface LibraryCollectionsTabProps {
  collections: AnnotationCollection[];
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
  isCreating: boolean;
  onCreateCollection: (name: string, description: string, onSuccess: () => void) => void;
  onSelectCollection: (collectionId: string) => void;
  onRequestDelete: (col: AnnotationCollection) => void;
}

export const LibraryCollectionsTab: React.FC<LibraryCollectionsTabProps> = ({
  collections,
  isLoading,
  isError,
  onRetry,
  isCreating,
  onCreateCollection,
  onSelectCollection,
  onRequestDelete,
}) => {
  const [newColName, setNewColName] = useState('');
  const [newColDesc, setNewColDesc] = useState('');

  const handleCreate = () => {
    if (!newColName.trim()) return;
    onCreateCollection(newColName, newColDesc, () => {
      setNewColName('');
      setNewColDesc('');
    });
  };

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Create Collection
        </h2>
        <div className="flex flex-col sm:flex-row gap-2">
          <div className="flex-1">
            <label htmlFor="library-new-collection-name" className="sr-only">
              Collection name
            </label>
            <input
              id="library-new-collection-name"
              type="text"
              value={newColName}
              onChange={(e) => setNewColName(e.target.value)}
              placeholder="Collection name (e.g. Midterm Prep)"
              className="w-full h-9 px-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-xs text-[var(--text-primary)]"
            />
          </div>
          <div className="flex-1">
            <label htmlFor="library-new-collection-desc" className="sr-only">
              Collection description
            </label>
            <input
              id="library-new-collection-desc"
              type="text"
              value={newColDesc}
              onChange={(e) => setNewColDesc(e.target.value)}
              placeholder="Optional description..."
              className="w-full h-9 px-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-xs text-[var(--text-primary)]"
            />
          </div>
          <Button
            variant="primary"
            disabled={!newColName.trim() || isCreating}
            onClick={handleCreate}
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Create</span>
          </Button>
        </div>
      </Card>

      {isLoading ? (
        <div
          className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3"
          aria-busy="true"
          aria-label="Loading collections"
        >
          <Skeleton className="h-24 w-full" rounded="lg" />
          <Skeleton className="h-24 w-full" rounded="lg" />
          <Skeleton className="h-24 w-full" rounded="lg" />
        </div>
      ) : isError ? (
        <Card className="p-8 text-center space-y-3" role="alert">
          <div className="w-10 h-10 rounded-lg bg-rose-500/10 border border-rose-500/20 flex items-center justify-center mx-auto text-rose-600 dark:text-rose-400">
            <AlertTriangle className="w-5 h-5" />
          </div>
          <h2 className="text-sm font-semibold text-[var(--text-primary)]">
            Unable to load collections
          </h2>
          <p className="text-xs text-[var(--text-secondary)] max-w-md mx-auto">
            Could not fetch your highlight collections. Check your connection and try again.
          </p>
          <Button size="sm" variant="secondary" onClick={onRetry}>
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Retry</span>
          </Button>
        </Card>
      ) : collections.length === 0 ? (
        <EmptyState
          icon={<FolderOpen className="w-5 h-5" />}
          title="No collections yet"
          description="Group related highlights across courses into flat collections like Midterm Prep or Computer Networks."
        />
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {collections.map((col) => (
            <Card key={col.id} className="flex items-start justify-between gap-3">
              <button
                type="button"
                onClick={() => onSelectCollection(col.id)}
                className="text-left min-w-0 flex-1 space-y-1 group"
              >
                <h3 className="text-sm font-medium text-[var(--text-primary)] group-hover:text-[var(--accent-primary)] truncate">
                  {col.name}
                </h3>
                {col.description && (
                  <p className="text-xs text-[var(--text-secondary)] line-clamp-2">
                    {col.description}
                  </p>
                )}
              </button>
              <button
                type="button"
                aria-label={`Delete collection ${col.name}`}
                onClick={() => onRequestDelete(col)}
                className="p-1.5 rounded text-[var(--text-muted)] hover:text-rose-500 hover:bg-rose-500/10 shrink-0"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
};
