import React from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { AlertTriangle, ArrowLeft, Code, Columns, Eye, RotateCcw, Save, ShieldAlert, Trash2 } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { useNoteStudio } from '@/components/studio/useNoteStudio';
import { StudioMetadataForm } from '@/components/studio/StudioMetadataForm';
import { StudioSectionsEditor } from '@/components/studio/StudioSectionsEditor';
import { StudioQuizEditor } from '@/components/studio/StudioQuizEditor';
import { StudioVersionManager } from '@/components/studio/StudioVersionManager';
import {
  StudioFullPreview,
  StudioJsonPanel,
  StudioSplitPreview,
} from '@/components/studio/StudioPreviewPanels';
import { StudioDeleteModal } from '@/components/studio/StudioDeleteModal';

export const NoteStudioPage: React.FC = () => {
  const { noteId } = useParams<{ noteId?: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();
  const isModeratorOrAdmin = user?.role === 'moderator' || user?.role === 'admin';

  const {
    isEditing,
    note,
    setNote,
    loading,
    loadError,
    reloadNote,
    saving,
    activeTab,
    setActiveTab,
    activeSectionIdx,
    setActiveSectionIdx,
    activeQuestionIdx,
    setActiveQuestionIdx,
    rawJsonText,
    setRawJsonText,
    copiedJson,
    deleteConfirmOpen,
    setDeleteConfirmOpen,
    questionsList,
    handleSave,
    handleDelete,
    handleJsonImport,
    copyJsonToClipboard,
    addSection,
    removeSection,
    moveSection,
    addQuestion,
    removeQuestion,
  } = useNoteStudio(noteId);

  if (!user || !isModeratorOrAdmin) {
    return (
      <div className="min-h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 flex items-center justify-center p-6">
        <div className="max-w-md w-full bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-8 text-center space-y-4 shadow-sm">
          <div className="w-12 h-12 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-600 dark:text-amber-400 flex items-center justify-center mx-auto">
            <ShieldAlert className="w-6 h-6" />
          </div>
          <h2 className="text-xl font-bold text-zinc-900 dark:text-zinc-100">Access Restricted</h2>
          <p className="text-xs text-zinc-600 dark:text-zinc-400 leading-relaxed">
            Note Studio is reserved exclusively for Course Moderators and Administrators. Your current role does not have authorization to curate or publish lecture notes.
          </p>
          <button
            type="button"
            onClick={() => navigate('/terms')}
            className="w-full py-2 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-medium text-xs transition-colors"
          >
            Return to Curriculum
          </button>
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="min-h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 flex items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="w-6 h-6 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
          <p className="text-xs text-zinc-500 dark:text-zinc-400">Loading lecture note into Studio...</p>
        </div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="min-h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 flex items-center justify-center p-6">
        <div className="max-w-md w-full bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-8 text-center space-y-4 shadow-sm">
          <div className="w-12 h-12 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-400 flex items-center justify-center mx-auto">
            <AlertTriangle className="w-6 h-6" />
          </div>
          <h2 className="text-lg font-bold text-zinc-900 dark:text-zinc-100">Unable to Load Lecture</h2>
          <p className="text-xs text-zinc-600 dark:text-zinc-400 leading-relaxed">
            {loadError}
          </p>
          <div className="flex items-center justify-center gap-2">
            <button
              type="button"
              onClick={reloadNote}
              className="inline-flex items-center gap-1.5 py-2 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-medium text-xs transition-colors"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Retry</span>
            </button>
            <button
              type="button"
              onClick={() => navigate('/terms')}
              className="py-2 px-4 rounded-lg border border-zinc-200 dark:border-white/10 text-xs font-medium text-zinc-700 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-white/[0.06] transition-colors"
            >
              Back to Curriculum
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="h-[calc(100vh-3.5rem)] bg-slate-50 dark:bg-[#09090b] text-zinc-800 dark:text-zinc-200 flex flex-col font-sans transition-colors overflow-hidden">
      <header className="shrink-0 h-14 bg-white dark:bg-[#0e0e11] border-b border-zinc-200 dark:border-white/[0.08] px-4 sm:px-6 flex items-center justify-between gap-4 z-20 select-none">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            aria-label="Back to Terms"
            onClick={() => navigate('/terms')}
            className="p-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.03] hover:bg-zinc-100 dark:hover:bg-white/[0.08] text-zinc-600 dark:text-zinc-300 transition-colors shrink-0"
            title="Back to Terms"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="flex items-center gap-2 truncate text-xs">
            <span className="font-semibold text-blue-600 dark:text-blue-400">Note Studio</span>
            <span className="text-zinc-400 dark:text-zinc-500">/</span>
            <span className="font-mono text-zinc-500 dark:text-zinc-400 truncate">
              {note.note_id || 'new-note'}
            </span>
          </div>
        </div>

        <div
          role="tablist"
          aria-label="Studio workspace views"
          className="flex items-center p-0.5 rounded-lg bg-zinc-100 dark:bg-white/[0.04] border border-zinc-200 dark:border-white/10 text-xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'editor'}
            onClick={() => setActiveTab('editor')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-md transition-colors ${
              activeTab === 'editor'
                ? 'bg-white dark:bg-zinc-800 text-zinc-900 dark:text-zinc-100 font-medium shadow-sm'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
            }`}
          >
            <Columns className="w-3.5 h-3.5" />
            <span>Split Editor</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'preview'}
            onClick={() => setActiveTab('preview')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-md transition-colors ${
              activeTab === 'preview'
                ? 'bg-white dark:bg-zinc-800 text-zinc-900 dark:text-zinc-100 font-medium shadow-sm'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
            }`}
          >
            <Eye className="w-3.5 h-3.5" />
            <span>Full Preview</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'json'}
            onClick={() => setActiveTab('json')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-md transition-colors ${
              activeTab === 'json'
                ? 'bg-white dark:bg-zinc-800 text-zinc-900 dark:text-zinc-100 font-medium shadow-sm'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
            }`}
          >
            <Code className="w-3.5 h-3.5" />
            <span>JSON</span>
          </button>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {isEditing && (
            <button
              type="button"
              aria-label="Delete Note"
              onClick={() => setDeleteConfirmOpen(true)}
              disabled={saving}
              className="p-1.5 rounded-lg text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/20 border border-zinc-200 dark:border-white/10 transition-colors"
              title="Delete Note"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          )}
          <button
            type="button"
            onClick={() => handleSave('draft')}
            disabled={saving}
            className="px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-white dark:bg-white/[0.03] hover:bg-zinc-100 dark:hover:bg-white/[0.08] text-xs font-medium text-zinc-700 dark:text-zinc-200 transition-colors"
          >
            Save Draft
          </button>
          <button
            type="button"
            onClick={() => handleSave('approved')}
            disabled={saving}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium transition-colors shadow-sm disabled:opacity-50"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{saving ? 'Saving...' : 'Publish'}</span>
          </button>
        </div>
      </header>

      <section aria-label="Note studio workspace" className="flex-1 flex overflow-hidden">
        {activeTab === 'editor' && (
          <div className="flex-1 flex flex-col lg:flex-row overflow-hidden">
            <div className="w-full lg:w-1/2 border-r border-zinc-200 dark:border-white/[0.08] overflow-y-auto p-4 sm:p-6 space-y-6">
              <StudioVersionManager
                note={note}
                onRolledBack={reloadNote}
              />
              <StudioMetadataForm note={note} onChange={setNote} isEditing={isEditing} />
              {note.content_format === 'html_package' && (
                <div className="rounded-lg border border-blue-500/20 bg-blue-500/5 px-3.5 py-2.5 text-xs text-zinc-600 dark:text-zinc-300">
                  Interactive HTML body content is managed via the lecture CLI (`lecture:publish`). Saving here updates metadata, tags, quiz questions, and approval status without altering your HTML package versions.
                </div>
              )}
              <StudioSectionsEditor
                sections={note.sections}
                activeSectionIdx={activeSectionIdx}
                onSelectSection={setActiveSectionIdx}
                onAddSection={addSection}
                onRemoveSection={removeSection}
                onMoveSection={moveSection}
                onUpdateNote={setNote}
              />
              <StudioQuizEditor
                questionsList={questionsList}
                activeQuestionIdx={activeQuestionIdx}
                onSelectQuestion={setActiveQuestionIdx}
                onAddQuestion={addQuestion}
                onRemoveQuestion={removeQuestion}
                onUpdateNote={setNote}
              />
            </div>

            <StudioSplitPreview
              note={note}
              activeSectionIdx={activeSectionIdx}
              questionsCount={questionsList.length}
            />
          </div>
        )}

        {activeTab === 'preview' && (
          <StudioFullPreview note={note} questionsCount={questionsList.length} />
        )}

        {activeTab === 'json' && (
          <StudioJsonPanel
            rawJsonText={rawJsonText}
            copiedJson={copiedJson}
            onChangeJson={setRawJsonText}
            onCopy={copyJsonToClipboard}
            onImport={handleJsonImport}
          />
        )}
      </section>

      <StudioDeleteModal
        isOpen={deleteConfirmOpen}
        noteId={note.note_id}
        onCancel={() => setDeleteConfirmOpen(false)}
        onConfirm={handleDelete}
      />
    </div>
  );
};

export default NoteStudioPage;
