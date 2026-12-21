import React, { useEffect, useState } from 'react';
import { Note } from '@/types/note';
import { api } from '@/services/apiClient';
import { clearNotesCache } from '@/services/notesService';
import { Badge, Button, Card } from '@/shared/ui';
import { IsolatedLectureFrame } from '@/features/lecture-bridge/IsolatedLectureFrame';
import { Eye, GitBranch, RotateCcw, X } from 'lucide-react';
import { toast } from 'sonner';

interface StudioVersionManagerProps {
  note: Note;
  onRolledBack: () => void;
}

export const StudioVersionManager: React.FC<StudioVersionManagerProps> = ({
  note,
  onRolledBack,
}) => {
  const [previewVersion, setPreviewVersion] = useState<number | null>(null);
  const [rollingBackVersion, setRollingBackVersion] = useState<number | null>(null);
  const [confirmRollbackVersion, setConfirmRollbackVersion] = useState<number | null>(null);

  useEffect(() => {
    setPreviewVersion(null);
    setConfirmRollbackVersion(null);
  }, [note.note_id]);

  const isHtmlPackage = note.content_format === 'html_package' && Boolean(note.html_package);
  const pkg = note.html_package;

  const handleRollback = async (version: number) => {
    if (rollingBackVersion !== null) return;
    setRollingBackVersion(version);
    try {
      await api.post(`/api/notes/${encodeURIComponent(note.note_id)}/versions/${version}/rollback`);
      clearNotesCache();
      setConfirmRollbackVersion(null);
      toast.success(`Rolled back "${note.note_id}" to version ${version}`);
      onRolledBack();
    } catch (err: any) {
      toast.error(err?.message || 'Rollback failed');
    } finally {
      setRollingBackVersion(null);
    }
  };

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3">
        <div className="flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-[var(--accent-primary)]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
            HTML Package &amp; Version History
          </h3>
        </div>
        <div className="flex items-center gap-1.5">
          <Badge tone={isHtmlPackage ? 'accent' : 'neutral'}>
            {isHtmlPackage ? 'html_package' : 'legacy_json'}
          </Badge>
          <Badge tone={note.approval_status === 'approved' ? 'success' : 'warning'}>
            {note.approval_status}
          </Badge>
        </div>
      </div>

      {isHtmlPackage && pkg ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
            <div className="p-2.5 rounded-md bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
              <span className="text-[11px] text-[var(--text-muted)] block">Active Version</span>
              <span className="font-mono font-semibold text-[var(--text-primary)]">
                v{pkg.current_version}
              </span>
            </div>
            <div className="p-2.5 rounded-md bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
              <span className="text-[11px] text-[var(--text-muted)] block">Content Checksum</span>
              <span className="font-mono text-[11px] text-[var(--text-secondary)] break-all">
                {pkg.content_checksum.slice(0, 20)}...
              </span>
            </div>
          </div>

          <div className="space-y-2">
            <span className="text-[11px] font-medium text-[var(--text-muted)]">
              Immutable Published Versions ({pkg.versions.length})
            </span>
            <div className="space-y-1.5">
              {[...pkg.versions]
                .sort((a, b) => b.version - a.version)
                .map((ver) => {
                  const isActive = ver.version === pkg.current_version;
                  return (
                    <div
                      key={ver.version}
                      className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-xs"
                    >
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold text-[var(--text-primary)]">
                            v{ver.version}
                          </span>
                          {isActive && <Badge tone="success">Active</Badge>}
                          <span className="text-[11px] font-mono text-[var(--text-muted)]">
                            {ver.checksum.slice(0, 12)}
                          </span>
                        </div>
                        <p className="text-[11px] text-[var(--text-muted)]">
                          {ver.created_by ? `By ${ver.created_by} · ` : ''}
                          {ver.created_at}
                        </p>
                      </div>

                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            setPreviewVersion((prev) => (prev === ver.version ? null : ver.version))
                          }
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>{previewVersion === ver.version ? 'Hide' : 'Preview'}</span>
                        </Button>
                        {confirmRollbackVersion === ver.version ? (
                          <div className="flex items-center gap-1">
                            <Button
                              size="sm"
                              variant="primary"
                              disabled={rollingBackVersion !== null}
                              onClick={() => handleRollback(ver.version)}
                            >
                              {rollingBackVersion === ver.version ? 'Rolling back...' : `Confirm v${ver.version}`}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={rollingBackVersion !== null}
                              onClick={() => setConfirmRollbackVersion(null)}
                            >
                              Cancel
                            </Button>
                          </div>
                        ) : (
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={isActive || rollingBackVersion !== null}
                            onClick={() => setConfirmRollbackVersion(ver.version)}
                          >
                            <RotateCcw className="w-3.5 h-3.5" />
                            <span>
                              {rollingBackVersion === ver.version ? 'Rolling back...' : 'Rollback'}
                            </span>
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
            </div>
          </div>

          {previewVersion !== null && (
            <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[var(--text-primary)]">
                  Isolated Preview — v{previewVersion}
                </span>
                <button
                  type="button"
                  aria-label="Close version preview"
                  onClick={() => setPreviewVersion(null)}
                  className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              <IsolatedLectureFrame
                noteId={note.note_id}
                title={`${note.topic_title} (v${previewVersion})`}
                version={previewVersion}
              />
            </div>
          )}
        </div>
      ) : (
        <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
          This lecture uses the legacy JSON/Markdown format. Author and publish an HTML version from Git:
        </p>
      )}

      <div className="p-2.5 rounded-md bg-[var(--bg-subtle)] text-[11px] font-mono text-[var(--text-secondary)] space-y-1">
        <div>npm run lecture:validate -- --id {note.note_id}</div>
        <div>npm run lecture:build -- --id {note.note_id}</div>
        <div>npm run lecture:publish -- --id {note.note_id}</div>
      </div>
    </Card>
  );
};
