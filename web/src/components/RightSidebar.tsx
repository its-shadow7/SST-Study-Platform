import React, { useState, useEffect } from 'react';
import { NoteSection } from '@/types/note';
import { AlignLeft, Highlighter } from 'lucide-react';
import { AnnotationItem } from '@/features/annotations/annotationsService';
import { HighlightsPanel } from '@/features/annotations/HighlightsPanel';

interface RightSidebarProps {
  noteId: string;
  sections: NoteSection[];
  externalActiveSectionId?: string;
  onNavigateSection?: (sectionId: string) => void;
  annotations?: AnnotationItem[];
  annotationsError?: string | null;
  onRetryAnnotations?: () => void;
  detachedAnnotationIds?: Set<string>;
  onJumpAnnotation?: (annotation: AnnotationItem) => void;
  onEditAnnotation?: (annotation: AnnotationItem) => void;
  onDeleteAnnotation?: (annotationId: string) => void;
}

export const RightSidebar: React.FC<RightSidebarProps> = ({
  sections,
  externalActiveSectionId,
  onNavigateSection,
  annotations,
  annotationsError,
  onRetryAnnotations,
  detachedAnnotationIds,
  onJumpAnnotation,
  onEditAnnotation,
  onDeleteAnnotation,
}) => {
  const [activeTab, setActiveTab] = useState<'outline' | 'highlights'>('outline');
  const [activeSectionId, setActiveSectionId] = useState<string>('');
  const supportsHighlights = Array.isArray(annotations);
  const effectiveActiveSectionId = externalActiveSectionId || activeSectionId;

  // Intersection observer for Table of Contents (parent DOM sections)
  useEffect(() => {
    if (sections.length > 0 && !sections.some((s) => s.section_id === activeSectionId)) {
      setActiveSectionId(sections[0].section_id);
    }
    if (externalActiveSectionId !== undefined || typeof IntersectionObserver === 'undefined') {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        const visibleEntries = entries.filter((e) => e.isIntersecting);
        if (visibleEntries.length > 0) {
          visibleEntries.sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
          setActiveSectionId(visibleEntries[0].target.id);
        }
      },
      {
        rootMargin: '-10% 0px -65% 0px',
        threshold: [0, 0.25, 0.5],
      }
    );

    sections.forEach((sec) => {
      const el =
        document.getElementById(sec.section_id) ||
        document.getElementById(`section-${sec.section_id}`);
      if (el) observer.observe(el);
    });

    return () => observer.disconnect();
  }, [sections, activeSectionId, externalActiveSectionId]);

  const scrollToSection = (sectionId: string) => {
    if (onNavigateSection) {
      onNavigateSection(sectionId);
      setActiveSectionId(sectionId);
      return;
    }
    const el =
      document.getElementById(sectionId) ||
      document.getElementById(`section-${sectionId}`);
    if (el) {
      const reducedMotion = Boolean(
        typeof window.matchMedia === 'function' &&
          window.matchMedia('(prefers-reduced-motion: reduce)').matches
      );
      el.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'start' });
      setActiveSectionId(sectionId);
    }
  };

  return (
    <aside
      className="shrink-0 sticky top-14 h-[calc(100vh-3.5rem)] hidden xl:flex flex-col select-none transition-all duration-200 w-72 border-l border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur-sm"
      aria-label="On This Page outline and highlights"
    >
      <div className="flex items-center justify-between px-3 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 shrink-0">
        {supportsHighlights ? (
          <div
            role="tablist"
            aria-label="Lecture inspector panels"
            className="flex items-center p-0.5 rounded-md bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs w-full"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'outline'}
              onClick={() => setActiveTab('outline')}
              className={`flex-1 flex items-center justify-center gap-1.5 px-2 py-1 rounded transition-colors ${
                activeTab === 'outline'
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] font-medium shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <AlignLeft className="w-3.5 h-3.5" />
              <span>Outline</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'highlights'}
              onClick={() => setActiveTab('highlights')}
              className={`flex-1 flex items-center justify-center gap-1.5 px-2 py-1 rounded transition-colors ${
                activeTab === 'highlights'
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] font-medium shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Highlighter className="w-3.5 h-3.5" />
              <span>Highlights ({annotations?.length || 0})</span>
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-2 px-1 text-xs font-medium text-[var(--text-primary)]">
            <AlignLeft className="w-3.5 h-3.5 text-[var(--text-muted)]" />
            <span>On This Page</span>
          </div>
        )}
      </div>

      {activeTab === 'highlights' && supportsHighlights ? (
        <div className="flex-1 overflow-y-auto">
          <HighlightsPanel
            annotations={annotations || []}
            detachedIds={detachedAnnotationIds}
            error={annotationsError}
            onRetry={onRetryAnnotations}
            onJump={(ann) => onJumpAnnotation?.(ann)}
            onEdit={(ann) => onEditAnnotation?.(ann)}
            onDelete={(id) => onDeleteAnnotation?.(id)}
          />
        </div>
      ) : (
        <div className="flex-1 py-4 pl-5 pr-3 overflow-y-auto">
          <nav className="flex flex-col space-y-1 text-sm" aria-label="Page sections">
            {sections.map((sec) => {
              const isActive = sec.section_id === effectiveActiveSectionId;
              return (
                <button
                  key={sec.section_id}
                  onClick={() => scrollToSection(sec.section_id)}
                  className={`group flex items-start text-left py-1.5 pl-3 -ml-px transition-all duration-150 border-l ${
                    isActive
                      ? 'border-[var(--accent-primary)] text-[var(--accent-primary)] font-medium'
                      : 'border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]'
                  }`}
                >
                  <span className="line-clamp-2 leading-snug text-[13px]">{sec.heading}</span>
                </button>
              );
            })}
          </nav>
        </div>
      )}
    </aside>
  );
};
