import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { NoteIndexItem } from '@/types/note';
import { useAuth } from '@/context/AuthContext';
import { useCurriculumConfig } from '@/services/curriculumService';
import { Badge, Card } from '@/shared/ui';
import { ArrowRight, GraduationCap, Layers, Lock, Search } from 'lucide-react';
import { toast } from 'sonner';

interface TermsPageProps {
  notes: NoteIndexItem[];
}

type AvailabilityFilter = 'all' | 'available' | 'locked';

export const TermsPage: React.FC<TermsPageProps> = ({ notes }) => {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { total_terms: totalTerms, terms_per_year: termsPerYear } = useCurriculumConfig();

  const isPrivileged = user?.role === 'admin' || user?.role === 'moderator' || user?.is_special;
  const maxAllowedTerm = isPrivileged ? totalTerms : (user?.max_allowed_term ?? totalTerms);
  const yearOfStudy = user?.year_of_study ?? Math.max(1, Math.floor(totalTerms / termsPerYear));
  const batchYear = user?.batch_year;
  const totalYears = Math.max(1, Math.ceil(totalTerms / termsPerYear));

  const [availability, setAvailability] = useState<AvailabilityFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');

  const allTerms = useMemo(() => {
    return Array.from({ length: totalTerms }, (_, i) => {
      const termNumber = i + 1;
      const termName = `Term ${termNumber}`;
      const termNotes = notes.filter((n) => n.term.toLowerCase() === termName.toLowerCase());
      const subjects = Array.from(new Set(termNotes.map((n) => n.subject_code)));
      const hasHtml = termNotes.some((n) => n.content_format === 'html_package');
      const isLocked = termNumber > maxAllowedTerm;
      const yearNumber = Math.ceil(termNumber / termsPerYear);
      const termInYear = ((termNumber - 1) % termsPerYear) + 1;
      const isCurrentYear = yearNumber === yearOfStudy;
      const isActiveTerm = termNumber === (user?.active_term || 1);

      return {
        id: termNumber,
        name: termName,
        slug: `term-${termNumber}`,
        yearNumber,
        termInYear,
        notesCount: termNotes.length,
        subjects,
        hasHtml,
        isLocked,
        isCurrentYear,
        isActiveTerm,
        termNotes,
        firstNote: termNotes[0] || null,
      };
    });
  }, [notes, maxAllowedTerm, yearOfStudy, user?.active_term, totalTerms, termsPerYear]);

  const filteredTerms = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allTerms.filter((term) => {
      if (availability === 'available' && term.isLocked) return false;
      if (availability === 'locked' && !term.isLocked) return false;
      if (!q) return true;
      return (
        term.name.toLowerCase().includes(q) ||
        term.subjects.some((s) => s.toLowerCase().includes(q)) ||
        term.termNotes.some((n) => n.topic_title.toLowerCase().includes(q))
      );
    });
  }, [allTerms, availability, searchQuery]);

  const termsByYear = useMemo(() => {
    const groups = new Map<number, typeof filteredTerms>();
    filteredTerms.forEach((term) => {
      const existing = groups.get(term.yearNumber) || [];
      existing.push(term);
      groups.set(term.yearNumber, existing);
    });
    return Array.from(groups.entries()).sort((a, b) => a[0] - b[0]);
  }, [filteredTerms]);

  const handleSelectTerm = (term: (typeof allTerms)[0]) => {
    if (term.isLocked) {
      toast.error(
        `Term ${term.id} is locked. As a Year ${yearOfStudy} student${
          batchYear ? ` (Batch '${String(batchYear).slice(2)})` : ''
        }, you have access to Terms 1–${maxAllowedTerm}.`
      );
      return;
    }

    if (term.firstNote) {
      navigate(
        `/term/${term.slug}/${term.firstNote.subject_code.toLowerCase()}/${term.firstNote.note_id}`
      );
    } else {
      navigate(`/term/${term.slug}`);
    }
  };

  return (
    <div className="max-w-7xl mx-auto w-full px-3 sm:px-5 py-4 space-y-5">
      {/* Header */}
      <div className="border-b border-[var(--border-subtle)] pb-6 flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div className="space-y-2">
          <Badge tone="accent">
            <Layers className="w-3 h-3" />
            <span>Curriculum</span>
          </Badge>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-[var(--text-primary)]">
            Courses &amp; Academic Terms
          </h1>
          <p className="text-sm text-[var(--text-secondary)] max-w-2xl">
            {totalYears} academic years · {termsPerYear} terms per year ({totalTerms} terms total).
          </p>
        </div>

        {user && (
          <Card padding="sm" className="flex items-center gap-3 self-start md:self-auto">
            <div className="w-9 h-9 rounded-md bg-[var(--accent-subtle)] text-[var(--accent-primary)] flex items-center justify-center">
              <GraduationCap className="w-4 h-4" />
            </div>
            <div className="text-xs">
              <div className="font-medium text-[var(--text-primary)]">
                Year {yearOfStudy}
                {batchYear ? ` · Batch '${String(batchYear).slice(2)}` : ''}
              </div>
              <div className="text-[11px] font-mono text-[var(--text-muted)]">
                Access: Terms 1–{maxAllowedTerm} · Current: Term {user.active_term || 1}
              </div>
            </div>
          </Card>
        )}
      </div>

      {/* Filters + Search */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="inline-flex items-center gap-1 p-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-xs self-start">
          {(
            [
              { id: 'all', label: `All (${allTerms.length})` },
              { id: 'available', label: `Available (1–${maxAllowedTerm})` },
              { id: 'locked', label: 'Locked' },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={availability === item.id}
              onClick={() => setAvailability(item.id)}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                availability === item.id
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            aria-label="Search terms, subjects, or lectures"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search terms, subjects, or lectures..."
            className="w-full h-9 pl-8 pr-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-primary)]"
          />
        </div>
      </div>

      {/* Year Groups */}
      <div className="space-y-8">
        {termsByYear.map(([yearNum, yearTerms]) => (
          <section key={yearNum} className="space-y-3" aria-labelledby={`year-${yearNum}-heading`}>
            <div className="flex items-center gap-2">
              <h2
                id={`year-${yearNum}-heading`}
                className="text-sm font-semibold text-[var(--text-primary)]"
              >
                Academic Year {yearNum}
              </h2>
              {yearNum === yearOfStudy && <Badge tone="accent">Your Year</Badge>}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {yearTerms.map((term) => {
                const isLocked = term.isLocked;
                const cardBody = (
                  <>
                    <div className="space-y-2.5 w-full">
                      <div className="flex items-center justify-between gap-2">
                        <Badge tone={term.isActiveTerm ? 'accent' : 'neutral'}>
                          Y{term.yearNumber} · T{term.termInYear}
                        </Badge>
                        {term.isActiveTerm ? (
                          <Badge tone="success">Current Term</Badge>
                        ) : isLocked ? (
                          <span className="inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
                            <Lock className="w-3 h-3" />
                            <span>Locked</span>
                          </span>
                        ) : (
                          <span className="text-[11px] font-mono text-[var(--text-muted)]">
                            {term.notesCount} {term.notesCount === 1 ? 'lecture' : 'lectures'}
                          </span>
                        )}
                      </div>

                      <span className="block text-base font-semibold text-[var(--text-primary)]">
                        {term.name}
                      </span>

                      <div className="flex flex-wrap gap-1">
                        {isLocked ? (
                          <span className="text-[11px] text-[var(--text-muted)]">
                            Unlocks in Year {term.yearNumber}
                          </span>
                        ) : term.subjects.length > 0 ? (
                          <>
                            {term.subjects.map((subj) => (
                              <Badge key={subj}>{subj}</Badge>
                            ))}
                            {term.hasHtml && <Badge tone="accent">Interactive HTML</Badge>}
                          </>
                        ) : (
                          <span className="text-[11px] text-[var(--text-muted)]">
                            No lectures published yet
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="pt-3 mt-4 border-t border-[var(--border-subtle)] flex items-center justify-between text-xs text-[var(--text-secondary)] w-full">
                      <span>
                        {isLocked
                          ? 'Restricted'
                          : term.notesCount > 0
                            ? 'Open lectures'
                            : 'View term'}
                      </span>
                      {!isLocked && <ArrowRight className="w-3.5 h-3.5" />}
                    </div>
                  </>
                );

                if (isLocked) {
                  return (
                    <button
                      key={term.id}
                      type="button"
                      aria-disabled="true"
                      onClick={() => handleSelectTerm(term)}
                      className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:p-5 flex flex-col justify-between min-h-[175px] text-left w-full opacity-55 cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--bg-canvas)]"
                    >
                      {cardBody}
                    </button>
                  );
                }

                return (
                  <button
                    key={term.id}
                    type="button"
                    onClick={() => handleSelectTerm(term)}
                    className={`rounded-lg border bg-[var(--bg-surface)] p-4 sm:p-5 flex flex-col justify-between min-h-[175px] text-left w-full transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--bg-subtle)]/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--bg-canvas)] ${
                      term.isActiveTerm
                        ? 'border-[var(--accent-primary)] ring-1 ring-[var(--accent-primary)]/30'
                        : 'border-[var(--border-subtle)]'
                    }`}
                  >
                    {cardBody}
                  </button>
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
};

export default TermsPage;
