import React from 'react';
import { QuizQuestion } from '@/types/note';

export interface QuestionFeedback {
  is_correct: boolean;
  correct_option_ids: string[];
  explanation: string;
}

export interface SavedQuizAttempt {
  note_id: string;
  selected_answers: Record<string, string[]>;
  checked_questions: Record<string, boolean>;
  is_completed: boolean;
  score: number;
  total_questions: number;
  percentage: number;
  question_feedback?: Record<string, QuestionFeedback>;
}

/**
 * Computes local feedback ONLY for unsaved Note Studio previews (where noteId is absent).
 * Live student quizzes must rely strictly on server-returned question_feedback.
 */
export function buildPreviewQuestionFeedback(
  question: QuizQuestion | undefined,
  answersMap: Record<string, string[]>
): QuestionFeedback | undefined {
  if (!question) return undefined;
  const userAns = answersMap[question.id] || [];
  const correctAns = question.correctOptionIds || [];
  const isCorrect =
    correctAns.length > 0 &&
    userAns.length === correctAns.length &&
    userAns.every((id) => correctAns.includes(id));
  return {
    is_correct: isCorrect,
    correct_option_ids: correctAns,
    explanation: question.explanation || '',
  };
}

export const DifficultyBadge: React.FC<{ difficulty: string }> = ({ difficulty }) => {
  switch (difficulty) {
    case 'easy':
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
          Easy
        </span>
      );
    case 'hard':
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-rose-500/10 text-rose-400 border border-rose-500/20">
          Hard
        </span>
      );
    case 'medium':
    default:
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-400 border border-amber-500/20">
          Medium
        </span>
      );
  }
};
