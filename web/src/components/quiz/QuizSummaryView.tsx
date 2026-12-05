import React from 'react';
import { Award, BookOpen, CheckCircle2, ChevronRight, RotateCcw, XCircle } from 'lucide-react';
import { Quiz } from '@/types/note';
import { QuizMarkdown } from '../QuizMarkdown';
import { DifficultyBadge, QuestionFeedback } from './quizHelpers';

interface QuizSummaryViewProps {
  quiz: Quiz;
  selectedAnswers: Record<string, string[]>;
  getQuestionFeedback: (qId: string) => QuestionFeedback | undefined;
  finalScore: number;
  totalQuestions: number;
  onReviewQuestions: () => void;
  onRetryIncorrect?: () => void;
  onOpenResetModal: () => void;
  onSwitchToNotes?: () => void;
  resetModal: React.ReactNode;
}

export const QuizSummaryView: React.FC<QuizSummaryViewProps> = ({
  quiz,
  selectedAnswers,
  getQuestionFeedback,
  finalScore,
  totalQuestions,
  onReviewQuestions,
  onRetryIncorrect,
  onOpenResetModal,
  onSwitchToNotes,
  resetModal,
}) => {
  const percentage = totalQuestions > 0 ? Math.round((finalScore / totalQuestions) * 100) : 0;

  return (
    <div className="max-w-3xl mx-auto py-6 px-4 animate-in fade-in duration-300">
      <div className="bg-white dark:bg-[#0c0c0f] border border-zinc-200 dark:border-white/10 rounded-2xl p-8 shadow-xl dark:shadow-2xl text-center relative overflow-hidden">
        <div className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-blue-500 via-indigo-500 to-purple-500" />

        <div className="inline-flex p-4 rounded-2xl bg-blue-500/10 text-blue-600 dark:text-blue-400 mb-4 border border-blue-500/20 shadow-inner">
          <Award className="w-12 h-12" />
        </div>
        <h2 className="text-3xl font-bold tracking-tight text-zinc-900 dark:text-zinc-100 mb-2">
          Topic Quiz Completed!
        </h2>
        <p className="text-zinc-600 dark:text-zinc-400 text-sm max-w-md mx-auto mb-6">
          You scored <span className="font-bold text-zinc-900 dark:text-zinc-100">{finalScore}</span> out of{' '}
          <span className="font-bold text-zinc-900 dark:text-zinc-100">{totalQuestions}</span> questions ({percentage}%).
          Your progress is saved to your student profile.
        </p>

        <div className="grid grid-cols-3 gap-3 max-w-md mx-auto mb-8">
          <div className="p-4 rounded-xl bg-zinc-50 dark:bg-white/[0.03] border border-zinc-200 dark:border-white/[0.08] shadow-sm dark:shadow-none">
            <div className="text-2xl font-bold text-emerald-600 dark:text-emerald-400">{finalScore}</div>
            <div className="text-xs text-zinc-500 dark:text-zinc-400 mt-1">Correct</div>
          </div>
          <div className="p-4 rounded-xl bg-zinc-50 dark:bg-white/[0.03] border border-zinc-200 dark:border-white/[0.08] shadow-sm dark:shadow-none">
            <div className="text-2xl font-bold text-rose-600 dark:text-rose-400">
              {totalQuestions - finalScore}
            </div>
            <div className="text-xs text-zinc-500 dark:text-zinc-400 mt-1">Incorrect</div>
          </div>
          <div className="p-4 rounded-xl bg-zinc-50 dark:bg-white/[0.03] border border-zinc-200 dark:border-white/[0.08] shadow-sm dark:shadow-none">
            <div className="text-2xl font-bold text-blue-600 dark:text-blue-400">{percentage}%</div>
            <div className="text-xs text-zinc-500 dark:text-zinc-400 mt-1">Accuracy</div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-center gap-3">
          <button
            onClick={onReviewQuestions}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 text-white font-semibold text-xs hover:bg-blue-500 transition-colors shadow-lg shadow-blue-500/20"
          >
            <span>Review Questions</span>
            <ChevronRight className="w-4 h-4" />
          </button>
          {onRetryIncorrect && finalScore < totalQuestions && (
            <button
              onClick={onRetryIncorrect}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-amber-500/15 border border-amber-500/30 hover:bg-amber-500/25 text-amber-700 dark:text-amber-300 font-semibold text-xs transition-colors"
            >
              <RotateCcw className="w-4 h-4" />
              <span>Retry Incorrect ({totalQuestions - finalScore})</span>
            </button>
          )}
          <button
            onClick={onOpenResetModal}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 hover:bg-zinc-100 dark:hover:bg-white/10 text-zinc-800 dark:text-zinc-200 font-semibold text-xs transition-colors shadow-sm dark:shadow-none"
          >
            <RotateCcw className="w-4 h-4 text-zinc-500 dark:text-zinc-400" />
            <span>Reset Entire Quiz</span>
          </button>
          {onSwitchToNotes && (
            <button
              onClick={onSwitchToNotes}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl border border-zinc-200 dark:border-white/10 bg-zinc-50 dark:bg-white/5 hover:bg-zinc-100 dark:hover:bg-white/10 text-zinc-800 dark:text-zinc-300 font-semibold text-xs transition-colors shadow-sm dark:shadow-none"
            >
              <BookOpen className="w-4 h-4" />
              <span>Back to Notes</span>
            </button>
          )}
        </div>
      </div>

      <div className="mt-10 space-y-4">
        <div className="flex items-center justify-between pb-2 border-b border-zinc-200 dark:border-white/[0.08]">
          <h3 className="text-base font-bold text-zinc-900 dark:text-zinc-100">Question-by-Question Audit</h3>
          <span className="text-xs text-zinc-500 dark:text-zinc-400 font-mono">
            {finalScore}/{totalQuestions} Correct
          </span>
        </div>

        {quiz.questions.map((q, idx) => {
          const userAns = selectedAnswers[q.id] || [];
          const feedback = getQuestionFeedback(q.id);
          const isCorrect = Boolean(feedback?.is_correct);
          const correctOptionIds = feedback?.correct_option_ids || [];
          const explanation = feedback?.explanation || '';

          return (
            <div
              key={q.id}
              className={`p-5 rounded-xl border text-left transition-all ${
                isCorrect
                  ? 'bg-emerald-500/[0.04] border-emerald-500/30'
                  : 'bg-rose-500/[0.04] border-rose-500/30'
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-zinc-500 dark:text-zinc-400">
                  <span>Q{idx + 1}</span>
                  <span>•</span>
                  <DifficultyBadge difficulty={q.difficulty} />
                  {q.subtopic && (
                    <>
                      <span className="hidden sm:inline">•</span>
                      <span className="hidden sm:inline text-xs text-zinc-500 dark:text-zinc-400">{q.subtopic}</span>
                    </>
                  )}
                </div>
                {isCorrect ? (
                  <span className="flex items-center gap-1.5 text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                    <CheckCircle2 className="w-4 h-4" /> Correct
                  </span>
                ) : (
                  <span className="flex items-center gap-1.5 text-xs font-semibold text-rose-600 dark:text-rose-400">
                    <XCircle className="w-4 h-4" /> Incorrect
                  </span>
                )}
              </div>

              <div className="font-semibold text-sm text-zinc-900 dark:text-zinc-100 mb-3 leading-relaxed">
                <QuizMarkdown content={q.question} />
              </div>

              <div className="text-xs space-y-2 mb-3">
                <div className="text-zinc-600 dark:text-zinc-400 flex flex-wrap items-baseline gap-1.5">
                  <span>Your answer:</span>
                  {userAns.length > 0 ? (
                    <span className="font-semibold text-zinc-800 dark:text-zinc-200 inline-flex flex-wrap items-center gap-1">
                      {userAns.map((id, uIdx) => (
                        <span key={id} className="inline-flex items-center">
                          {uIdx > 0 && <span className="mr-1 text-zinc-400 dark:text-zinc-500">,</span>}
                          <QuizMarkdown content={q.options.find((o) => o.id === id)?.text || id} isInline />
                        </span>
                      ))}
                    </span>
                  ) : (
                    <span className="font-semibold text-zinc-500 dark:text-zinc-400 italic">Not answered</span>
                  )}
                </div>
                {correctOptionIds.length > 0 && (
                  <div className="text-emerald-600 dark:text-emerald-400 font-semibold flex flex-wrap items-baseline gap-1.5">
                    <span>Correct answer:</span>
                    <span className="inline-flex flex-wrap items-center gap-1">
                      {correctOptionIds.map((id, cIdx) => (
                        <span key={id} className="inline-flex items-center">
                          {cIdx > 0 && <span className="mr-1 text-emerald-500/60">,</span>}
                          <QuizMarkdown content={q.options.find((o) => o.id === id)?.text || id} isInline />
                        </span>
                      ))}
                    </span>
                  </div>
                )}
              </div>

              {explanation && (
                <div className="text-xs p-3 rounded-lg bg-zinc-50 dark:bg-black/40 border border-zinc-200 dark:border-white/[0.06] text-zinc-700 dark:text-zinc-300 shadow-sm dark:shadow-none">
                  <span className="font-bold text-zinc-900 dark:text-zinc-100">Explanation: </span>
                  <QuizMarkdown content={explanation} isInline />
                </div>
              )}
            </div>
          );
        })}
      </div>

      {resetModal}
    </div>
  );
};
