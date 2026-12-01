import React from 'react';
import { QuizQuestion } from '@/types/note';

export interface SavedQuizAttempt {
  note_id: string;
  selected_answers: Record<string, string[]>;
  checked_questions: Record<string, boolean>;
  is_completed: boolean;
  score: number;
  total_questions: number;
  percentage: number;
}

export function isQuestionAnswersCorrect(
  question: QuizQuestion | undefined,
  answersMap: Record<string, string[]>
): boolean {
  if (!question) return false;
  const userAns = answersMap[question.id] || [];
  const correctAns = question.correctOptionIds || [];
  return (
    userAns.length === correctAns.length &&
    userAns.every((id) => correctAns.includes(id))
  );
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
