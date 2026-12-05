import React from 'react';
import { BookOpen, RotateCcw, Target } from 'lucide-react';
import { QuizQuestion } from '@/types/note';

interface QuizProgressHeaderProps {
  questions: QuizQuestion[];
  currentIndex: number;
  totalQuestions: number;
  checkedCount: number;
  correctCount: number;
  liveAccuracy: number;
  selectedAnswers: Record<string, string[]>;
  checkedQuestions: Record<string, boolean>;
  flaggedQuestions?: Record<string, boolean>;
  isQuestionCorrect: (qId: string) => boolean;
  onSelectQuestion: (idx: number) => void;
  onOpenResetModal: () => void;
  onSwitchToNotes?: () => void;
}

export const QuizProgressHeader: React.FC<QuizProgressHeaderProps> = ({
  questions,
  currentIndex,
  totalQuestions,
  checkedCount,
  correctCount,
  liveAccuracy,
  selectedAnswers,
  checkedQuestions,
  flaggedQuestions = {},
  isQuestionCorrect,
  onSelectQuestion,
  onOpenResetModal,
  onSwitchToNotes,
}) => (
  <>
    <div className="mb-4 flex items-center justify-between gap-3 pb-3 border-b border-zinc-200 dark:border-white/[0.08]">
      <div className="flex items-center gap-2">
        {checkedCount > 0 ? (
          <span className="flex items-center gap-1.5 text-xs font-mono px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
            <Target className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
            <span className="font-bold">{correctCount}/{checkedCount} Correct</span>
            <span className="text-emerald-500/60">•</span>
            <span>{liveAccuracy}%</span>
          </span>
        ) : (
          <span className="text-xs font-semibold text-zinc-500 dark:text-zinc-400 font-mono">
            {totalQuestions} Questions
          </span>
        )}
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <button
          onClick={onOpenResetModal}
          title="Reset all questions in this quiz"
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 hover:bg-rose-50 dark:hover:bg-rose-500/10 hover:border-rose-300 dark:hover:border-rose-500/30 text-xs font-semibold text-zinc-600 dark:text-zinc-400 hover:text-rose-600 dark:hover:text-rose-300 transition-all shadow-sm dark:shadow-none"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          <span className="hidden sm:inline">Reset Quiz</span>
          <span className="sm:hidden">Reset</span>
        </button>

        {onSwitchToNotes && (
          <button
            onClick={onSwitchToNotes}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 hover:bg-zinc-100 dark:hover:bg-white/10 text-xs font-semibold text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm dark:shadow-none"
          >
            <BookOpen className="w-3.5 h-3.5" />
            <span>Notes</span>
          </button>
        )}
      </div>
    </div>

    <div className="mb-6 space-y-3">
      <div className="flex items-center justify-between text-xs text-zinc-500 dark:text-zinc-400 font-mono">
        <span>Question {currentIndex + 1} of {totalQuestions}</span>
        <span>{Math.round(((currentIndex + 1) / totalQuestions) * 100)}% Traversed</span>
      </div>
      <div className="w-full h-1.5 bg-zinc-200 dark:bg-zinc-800 rounded-full overflow-hidden">
        <div
          className="h-full bg-blue-500 transition-all duration-300 rounded-full"
          style={{ width: `${((currentIndex + 1) / totalQuestions) * 100}%` }}
        />
      </div>

      <div className="flex flex-wrap gap-1.5 pt-1">
        {questions.map((q, idx) => {
          const hasAnswer = (selectedAnswers[q.id] || []).length > 0;
          const isCheckedQ = checkedQuestions[q.id];
          const isCurrent = idx === currentIndex;
          const isCorrect = isQuestionCorrect(q.id);

          let dotColor =
            'bg-zinc-100 dark:bg-white/[0.04] text-zinc-600 dark:text-zinc-400 border-zinc-200 dark:border-white/[0.06] hover:bg-zinc-200 dark:hover:bg-white/10';

          if (isCheckedQ) {
            dotColor = isCorrect
              ? 'bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border-emerald-500/60 font-bold hover:bg-emerald-500/30'
              : 'bg-rose-500/20 text-rose-700 dark:text-rose-400 border-rose-500/60 font-bold hover:bg-rose-500/30';
          } else if (hasAnswer) {
            dotColor =
              'bg-blue-500/15 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 border-blue-500/40 font-medium';
          }

          const ringStyle = isCurrent
            ? 'ring-2 ring-blue-500 ring-offset-2 ring-offset-white dark:ring-offset-[#09090b] shadow-md z-10 scale-105'
            : '';

          return (
            <button
              key={q.id}
              onClick={() => onSelectQuestion(idx)}
              aria-label={`Jump to question ${idx + 1}`}
              className={`relative w-7 h-7 text-xs rounded-lg border flex items-center justify-center transition-all ${dotColor} ${ringStyle}`}
            >
              {idx + 1}
              {flaggedQuestions[q.id] && (
                <span
                  aria-label={`Question ${idx + 1} flagged`}
                  className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-amber-500 ring-1 ring-white dark:ring-[#09090b]"
                />
              )}
            </button>
          );
        })}
      </div>
    </div>
  </>
);
