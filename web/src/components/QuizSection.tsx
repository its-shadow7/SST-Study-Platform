import React from 'react';
import { Quiz } from '@/types/note';
import { QuizMarkdown } from './QuizMarkdown';
import {
  CheckCircle2,
  XCircle,
  RotateCcw,
  ChevronRight,
  ChevronLeft,
  Sparkles,
  X,
  Keyboard,
  Check,
  Flag,
} from 'lucide-react';
import { DifficultyBadge } from './quiz/quizHelpers';
import { useQuizAttempt } from './quiz/useQuizAttempt';
import { QuizResetModal } from './quiz/QuizResetModal';
import { QuizSummaryView } from './quiz/QuizSummaryView';
import { QuizProgressHeader } from './quiz/QuizProgressHeader';

interface QuizSectionProps {
  quiz: Quiz;
  noteId?: string;
  onSwitchToNotes?: () => void;
}

export const QuizSection: React.FC<QuizSectionProps> = ({
  quiz,
  noteId,
  onSwitchToNotes,
}) => {
  const {
    currentIndex,
    setCurrentIndex,
    selectedAnswers,
    checkedQuestions,
    isCompleted,
    setIsCompleted,
    isLoadingSaved,
    loadError,
    retryLoadAttempt,
    isSavingAttempt,
    showResetModal,
    setShowResetModal,
    isResetting,
    totalQuestions,
    currentQ,
    currentSelected,
    isChecked,
    getQuestionFeedback,
    isQuestionCorrect,
    checkedCount,
    correctCount,
    liveAccuracy,
    calculateFinalScore,
    handleSelectOption,
    handleCheckAnswer,
    handleResetCurrentQuestion,
    handleRetryIncorrect,
    handleConfirmResetEntireQuiz,
    flaggedQuestions,
    toggleFlagQuestion,
    handleNext,
    handlePrev,
  } = useQuizAttempt(quiz, noteId);

  const resetModal = (
    <QuizResetModal
      isOpen={showResetModal}
      isResetting={isResetting}
      onClose={() => setShowResetModal(false)}
      onConfirm={handleConfirmResetEntireQuiz}
    />
  );

  if (isCompleted) {
    return (
      <QuizSummaryView
        quiz={quiz}
        selectedAnswers={selectedAnswers}
        getQuestionFeedback={getQuestionFeedback}
        finalScore={calculateFinalScore()}
        totalQuestions={totalQuestions}
        onReviewQuestions={() => {
          setIsCompleted(false);
          setCurrentIndex(0);
        }}
        onRetryIncorrect={handleRetryIncorrect}
        onOpenResetModal={() => setShowResetModal(true)}
        onSwitchToNotes={onSwitchToNotes}
        resetModal={resetModal}
      />
    );
  }

  if (!currentQ) {
    return (
      <div className="max-w-3xl mx-auto py-12 px-4 text-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-3">
        <p className="text-sm font-semibold text-[var(--text-primary)]">No quiz questions available</p>
        <p className="text-xs text-[var(--text-secondary)]">
          Practice questions for this lecture have not been added yet.
        </p>
        {onSwitchToNotes && (
          <button
            type="button"
            onClick={onSwitchToNotes}
            className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-colors"
          >
            Return to Lecture Notes
          </button>
        )}
      </div>
    );
  }

  const currentFeedback = isChecked ? getQuestionFeedback(currentQ.id) : undefined;
  const isCurrentQuestionCorrect = Boolean(isChecked && currentFeedback?.is_correct);

  return (
    <div className="max-w-3xl mx-auto py-6 px-4 animate-in fade-in duration-300">
      {loadError && (
        <div
          role="alert"
          className="mb-4 flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 text-xs text-amber-900 dark:text-amber-200"
        >
          <span>{loadError}</span>
          <button
            type="button"
            onClick={retryLoadAttempt}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-700 text-white font-semibold"
          >
            <RotateCcw className="w-3 h-3" />
            <span>Retry</span>
          </button>
        </div>
      )}
      <QuizProgressHeader
        questions={quiz.questions}
        currentIndex={currentIndex}
        totalQuestions={totalQuestions}
        checkedCount={checkedCount}
        correctCount={correctCount}
        liveAccuracy={liveAccuracy}
        selectedAnswers={selectedAnswers}
        checkedQuestions={checkedQuestions}
        flaggedQuestions={flaggedQuestions}
        isQuestionCorrect={isQuestionCorrect}
        onSelectQuestion={setCurrentIndex}
        onOpenResetModal={() => setShowResetModal(true)}
        onSwitchToNotes={onSwitchToNotes}
      />

      <div className="bg-white dark:bg-[#0c0c0f] border border-zinc-200 dark:border-white/10 rounded-2xl p-6 sm:p-8 shadow-sm dark:shadow-xl relative">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold text-zinc-700 dark:text-zinc-300 font-mono">
              Question {currentIndex + 1}
            </span>
            <span className="text-zinc-400 dark:text-zinc-600">•</span>
            <DifficultyBadge difficulty={currentQ.difficulty} />
            {currentQ.subtopic && (
              <>
                <span className="hidden sm:inline text-zinc-400 dark:text-zinc-600">•</span>
                <span className="hidden sm:inline text-xs text-zinc-500 dark:text-zinc-400 font-mono">
                  {currentQ.subtopic}
                </span>
              </>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => toggleFlagQuestion(currentQ.id)}
              aria-pressed={Boolean(flaggedQuestions[currentQ.id])}
              className={`flex items-center gap-1 px-2.5 py-0.5 rounded-md border text-[11px] font-medium transition-colors ${
                flaggedQuestions[currentQ.id]
                  ? 'bg-amber-500/15 border-amber-500/40 text-amber-700 dark:text-amber-300'
                  : 'bg-zinc-100 dark:bg-white/[0.04] border-zinc-200 dark:border-white/[0.08] text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-200'
              }`}
            >
              <Flag className="w-3 h-3" />
              <span>{flaggedQuestions[currentQ.id] ? 'Flagged' : 'Flag'}</span>
            </button>

            <span className="text-[11px] px-2.5 py-0.5 rounded-md bg-zinc-100 dark:bg-white/[0.04] border border-zinc-200 dark:border-white/[0.08] text-zinc-600 dark:text-zinc-400 font-mono">
              {currentQ.type === 'single_choice' ? 'Single Choice' : 'Multiple Choice (Select all)'}
            </span>

            {isChecked && (
              <button
                onClick={handleResetCurrentQuestion}
                title="Reset this question to attempt it again"
                className="flex items-center gap-1 px-2.5 py-0.5 rounded-md border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 hover:bg-zinc-100 dark:hover:bg-white/10 text-[11px] font-semibold text-zinc-700 dark:text-zinc-300 transition-colors"
              >
                <RotateCcw className="w-3 h-3 text-zinc-500 dark:text-zinc-400" />
                <span>Try Again</span>
              </button>
            )}
          </div>
        </div>

        <div className="text-base sm:text-lg font-semibold text-zinc-900 dark:text-zinc-100 mb-6 leading-relaxed">
          <QuizMarkdown content={currentQ.question} />
        </div>

        <div className="space-y-3 mb-6">
          {currentQ.options.map((opt) => {
            const isSelected = currentSelected.includes(opt.id);
            const isCorrectOption = Boolean(
              isChecked && currentFeedback?.correct_option_ids.includes(opt.id)
            );

            let optionStyle =
              'bg-white dark:bg-white/[0.02] border-zinc-200 dark:border-white/10 hover:bg-zinc-50 dark:hover:bg-white/[0.05] text-zinc-800 dark:text-zinc-200 shadow-sm dark:shadow-none';

            if (isChecked) {
              if (isCorrectOption) {
                optionStyle =
                  'bg-emerald-50 dark:bg-emerald-500/10 border-emerald-500/60 text-emerald-800 dark:text-emerald-300 font-semibold shadow-sm';
              } else if (isSelected && !isCorrectOption) {
                optionStyle =
                  'bg-rose-50 dark:bg-rose-500/10 border-rose-500/60 text-rose-800 dark:text-rose-300';
              } else {
                optionStyle =
                  'bg-zinc-50 dark:bg-white/[0.01] border-zinc-200 dark:border-white/[0.06] text-zinc-400 dark:text-zinc-500 opacity-60';
              }
            } else if (isSelected) {
              optionStyle =
                'bg-blue-50 dark:bg-blue-500/15 border-blue-500 text-blue-900 dark:text-blue-200 font-semibold ring-1 ring-blue-500';
            }

            return (
              <button
                key={opt.id}
                type="button"
                aria-pressed={isSelected}
                onClick={() => handleSelectOption(opt.id)}
                disabled={isChecked}
                className={`w-full p-4 rounded-xl border text-left flex items-start gap-3 transition-all ${optionStyle}`}
              >
                <div
                  className={`w-5 h-5 ${
                    currentQ.type === 'single_choice' ? 'rounded-full' : 'rounded-md'
                  } flex items-center justify-center shrink-0 mt-0.5 border transition-all ${
                    isChecked && isCorrectOption
                      ? 'bg-emerald-500 border-emerald-500 text-white shadow-sm shadow-emerald-500/30'
                      : isChecked && isSelected && !isCorrectOption
                      ? 'bg-rose-500 border-rose-500 text-white shadow-sm shadow-rose-500/30'
                      : isSelected
                      ? 'bg-blue-600 border-blue-500 text-white shadow-sm shadow-blue-500/30'
                      : 'border-zinc-300 dark:border-white/20 bg-zinc-100 dark:bg-white/[0.04]'
                  }`}
                >
                  {isChecked && isCorrectOption ? (
                    <Check className="w-3.5 h-3.5 stroke-[3]" />
                  ) : isChecked && isSelected && !isCorrectOption ? (
                    <X className="w-3.5 h-3.5 stroke-[3]" />
                  ) : isSelected ? (
                    currentQ.type === 'single_choice' ? (
                      <div className="w-2 h-2 rounded-full bg-white" />
                    ) : (
                      <Check className="w-3.5 h-3.5 stroke-[3]" />
                    )
                  ) : null}
                </div>
                <div className="text-sm leading-relaxed flex-1">
                  <QuizMarkdown content={opt.text} isInline />
                </div>
                {isChecked && isCorrectOption && (
                  <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                )}
                {isChecked && isSelected && !isCorrectOption && (
                  <XCircle className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
                )}
              </button>
            );
          })}
        </div>

        {isChecked && currentFeedback && (
          <div
            aria-live="polite"
            className={`p-4 rounded-xl border text-sm mb-6 animate-in fade-in slide-in-from-top-2 duration-200 ${
              isCurrentQuestionCorrect
                ? 'bg-emerald-50 dark:bg-emerald-500/[0.06] border-emerald-500/30'
                : 'bg-rose-50 dark:bg-rose-500/[0.06] border-rose-500/30'
            }`}
          >
            <div className="flex items-center justify-between mb-1.5">
              <div className="flex items-center gap-1.5 font-bold text-zinc-900 dark:text-zinc-100">
                <Sparkles className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                <span>Explanation</span>
              </div>
              {!isCurrentQuestionCorrect && (
                <button
                  onClick={handleResetCurrentQuestion}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-rose-600 dark:text-rose-300 hover:text-rose-700 dark:hover:text-white underline underline-offset-2 transition-colors"
                >
                  <RotateCcw className="w-3 h-3" />
                  <span>Try this question again</span>
                </button>
              )}
            </div>
            <div className="text-xs sm:text-sm text-zinc-700 dark:text-zinc-300 leading-relaxed font-sans">
              <QuizMarkdown content={currentFeedback.explanation} />
            </div>
          </div>
        )}

        <div className="flex flex-col sm:flex-row items-center justify-between gap-4 pt-4 border-t border-zinc-200 dark:border-white/[0.08]">
          <div className="flex items-center gap-2 w-full sm:w-auto justify-between sm:justify-start">
            <button
              onClick={handlePrev}
              disabled={currentIndex === 0}
              className="inline-flex items-center gap-1 px-4 py-2 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 disabled:opacity-40 disabled:cursor-not-allowed hover:bg-zinc-100 dark:hover:bg-white/10 text-xs font-semibold text-zinc-700 dark:text-zinc-300 transition-colors shadow-sm dark:shadow-none"
            >
              <ChevronLeft className="w-4 h-4" /> Previous
            </button>

            {isChecked && (
              <button
                onClick={handleResetCurrentQuestion}
                className="sm:hidden inline-flex items-center gap-1 px-3 py-2 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 text-xs font-semibold text-zinc-700 dark:text-zinc-300"
              >
                <RotateCcw className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400" />
                <span>Retry</span>
              </button>
            )}
          </div>

          <div className="flex items-center gap-2 w-full sm:w-auto justify-end">
            {!isChecked ? (
              <button
                onClick={handleCheckAnswer}
                disabled={currentSelected.length === 0 || isSavingAttempt || isLoadingSaved}
                className="w-full sm:w-auto px-6 py-2.5 rounded-xl bg-blue-600 text-white font-semibold text-xs disabled:opacity-40 disabled:cursor-not-allowed hover:bg-blue-500 transition-all shadow-lg shadow-blue-600/20"
              >
                {isSavingAttempt ? 'Checking...' : 'Check Answer'}
              </button>
            ) : (
              <button
                onClick={handleNext}
                className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-6 py-2.5 rounded-xl bg-blue-600 text-white font-semibold text-xs hover:bg-blue-500 transition-all shadow-lg shadow-blue-600/20"
              >
                <span>{currentIndex === totalQuestions - 1 ? 'View Results' : 'Next Question'}</span>
                <ChevronRight className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        <div className="hidden sm:flex items-center justify-center gap-2 pt-4 mt-2 border-t border-zinc-100 dark:border-white/[0.04] text-[11px] text-zinc-500 dark:text-zinc-500 font-mono select-none">
          <Keyboard className="w-3.5 h-3.5 text-zinc-400 dark:text-zinc-600" />
          <span>Shortcuts:</span>
          <span className="text-zinc-600 dark:text-zinc-400">[Enter] Check / Next</span>
          <span>•</span>
          <span className="text-zinc-600 dark:text-zinc-400">[← / →] Navigate</span>
          {isChecked && (
            <>
              <span>•</span>
              <span className="text-zinc-600 dark:text-zinc-400">[R] Retry</span>
            </>
          )}
        </div>
      </div>

      {resetModal}
    </div>
  );
};
