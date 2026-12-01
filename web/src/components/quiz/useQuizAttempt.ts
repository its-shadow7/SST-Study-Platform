import { useState, useEffect, useCallback, useMemo } from 'react';
import { Quiz, QuizQuestion } from '@/types/note';
import { api } from '@/services/apiClient';
import { useAuth } from '@/context/AuthContext';
import { toast } from 'sonner';
import { buildPreviewQuestionFeedback, QuestionFeedback, SavedQuizAttempt } from './quizHelpers';

export function useQuizAttempt(quiz: Quiz, noteId?: string) {
  const { user } = useAuth();

  const [currentIndex, setCurrentIndex] = useState<number>(0);
  const [selectedAnswers, setSelectedAnswers] = useState<Record<string, string[]>>({});
  const [checkedQuestions, setCheckedQuestions] = useState<Record<string, boolean>>({});
  const [questionFeedback, setQuestionFeedback] = useState<Record<string, QuestionFeedback>>({});
  const [serverScore, setServerScore] = useState<number>(0);
  const [isCompleted, setIsCompleted] = useState<boolean>(false);
  const [isLoadingSaved, setIsLoadingSaved] = useState<boolean>(Boolean(noteId));
  const [isSavingAttempt, setIsSavingAttempt] = useState<boolean>(false);
  const [showResetModal, setShowResetModal] = useState<boolean>(false);
  const [isResetting, setIsResetting] = useState<boolean>(false);

  const totalQuestions = quiz.questions.length;
  const currentQ: QuizQuestion = quiz.questions[currentIndex] || quiz.questions[0];
  const currentSelected = selectedAnswers[currentQ.id] || [];
  const isChecked = checkedQuestions[currentQ.id] || false;

  const getQuestionFeedback = useCallback(
    (qId: string): QuestionFeedback | undefined => {
      if (!checkedQuestions[qId]) return undefined;
      if (noteId) {
        return questionFeedback[qId];
      }
      const q = quiz.questions.find((item) => item.id === qId);
      return questionFeedback[qId] || buildPreviewQuestionFeedback(q, selectedAnswers);
    },
    [checkedQuestions, noteId, questionFeedback, quiz.questions, selectedAnswers]
  );

  const isQuestionCorrect = useCallback(
    (qId: string) => Boolean(getQuestionFeedback(qId)?.is_correct),
    [getQuestionFeedback]
  );

  const { checkedCount, correctCount, liveAccuracy } = useMemo(() => {
    let checked = 0;
    let correct = 0;
    quiz.questions.forEach((q) => {
      if (checkedQuestions[q.id]) {
        checked++;
        if (isQuestionCorrect(q.id)) {
          correct++;
        }
      }
    });
    const acc = checked > 0 ? Math.round((correct / checked) * 100) : 0;
    return { checkedCount: checked, correctCount: correct, liveAccuracy: acc };
  }, [quiz.questions, checkedQuestions, isQuestionCorrect]);

  const calculateFinalScore = useCallback(() => {
    if (noteId && isCompleted) {
      return serverScore;
    }
    return correctCount;
  }, [noteId, isCompleted, serverScore, correctCount]);

  useEffect(() => {
    if (!noteId || !user) {
      setIsLoadingSaved(false);
      return;
    }

    let isMounted = true;
    api
      .get<SavedQuizAttempt>(`/api/notes/${encodeURIComponent(noteId)}/quiz/attempt`)
      .then((attempt) => {
        if (!isMounted || !attempt) return;

        const savedAnswers = attempt.selected_answers || {};
        const savedChecked = attempt.checked_questions || {};
        const savedCompleted = Boolean(attempt.is_completed);

        setSelectedAnswers(savedAnswers);
        setCheckedQuestions(savedChecked);
        setQuestionFeedback(attempt.question_feedback || {});
        setServerScore(attempt.score ?? 0);
        setIsCompleted(savedCompleted);

        if (!savedCompleted) {
          const firstUncheckedIdx = quiz.questions.findIndex((q) => !savedChecked[q.id]);
          if (firstUncheckedIdx >= 0) {
            setCurrentIndex(firstUncheckedIdx);
          }
        }
      })
      .catch((err) => {
        console.warn('Could not load saved quiz attempt from server:', err);
      })
      .finally(() => {
        if (isMounted) setIsLoadingSaved(false);
      });

    return () => {
      isMounted = false;
    };
  }, [noteId, user, quiz.questions]);

  const persistAttempt = useCallback(
    async (
      newAnswers: Record<string, string[]>,
      newChecked: Record<string, boolean>,
      newCompleted: boolean
    ): Promise<SavedQuizAttempt | null> => {
      if (!noteId || !user) return null;

      setIsSavingAttempt(true);
      try {
        const res = await api.put<SavedQuizAttempt>(
          `/api/notes/${encodeURIComponent(noteId)}/quiz/attempt`,
          {
            selected_answers: newAnswers,
            checked_questions: newChecked,
            is_completed: newCompleted,
          }
        );
        if (res && typeof res === 'object') {
          setSelectedAnswers(res.selected_answers ?? newAnswers);
          setCheckedQuestions(res.checked_questions ?? newChecked);
          setQuestionFeedback(res.question_feedback || {});
          setServerScore(res.score ?? 0);
          setIsCompleted(Boolean(res.is_completed ?? newCompleted));
        }
        return res;
      } catch (err: any) {
        console.error('Failed to sync quiz attempt to database:', err);
        toast.error(err?.message || 'Failed to check answer. Please try again.');
        return null;
      } finally {
        setIsSavingAttempt(false);
      }
    },
    [noteId, user]
  );

  const handleSelectOption = (optId: string) => {
    if (isChecked || isSavingAttempt) return;

    if (currentQ.type === 'single_choice') {
      setSelectedAnswers((prev) => {
        const current = prev[currentQ.id] || [];
        if (current.includes(optId)) {
          const next = { ...prev };
          delete next[currentQ.id];
          return next;
        }
        return {
          ...prev,
          [currentQ.id]: [optId],
        };
      });
    } else {
      setSelectedAnswers((prev) => {
        const existing = prev[currentQ.id] || [];
        const next = existing.includes(optId)
          ? existing.filter((id) => id !== optId)
          : [...existing, optId];
        return {
          ...prev,
          [currentQ.id]: next,
        };
      });
    }
  };

  const handleCheckAnswer = useCallback(async () => {
    if (currentSelected.length === 0 || isSavingAttempt) return;

    const nextChecked = {
      ...checkedQuestions,
      [currentQ.id]: true,
    };

    if (noteId && user) {
      await persistAttempt(selectedAnswers, nextChecked, isCompleted);
    } else {
      setCheckedQuestions(nextChecked);
    }
  }, [
    currentSelected.length,
    isSavingAttempt,
    checkedQuestions,
    currentQ.id,
    noteId,
    user,
    persistAttempt,
    selectedAnswers,
    isCompleted,
  ]);

  const handleResetCurrentQuestion = useCallback(async () => {
    const updatedAnswers = { ...selectedAnswers };
    delete updatedAnswers[currentQ.id];

    const nextChecked = { ...checkedQuestions };
    delete nextChecked[currentQ.id];

    const nextFeedback = { ...questionFeedback };
    delete nextFeedback[currentQ.id];

    setSelectedAnswers(updatedAnswers);
    setCheckedQuestions(nextChecked);
    setQuestionFeedback(nextFeedback);
    if (isCompleted) {
      setIsCompleted(false);
    }

    if (noteId && user) {
      await persistAttempt(updatedAnswers, nextChecked, false);
    }
    toast.info(`Question ${currentIndex + 1} reset. You can try again.`);
  }, [
    currentQ.id,
    checkedQuestions,
    questionFeedback,
    isCompleted,
    selectedAnswers,
    noteId,
    user,
    persistAttempt,
    currentIndex,
  ]);

  const handleConfirmResetEntireQuiz = async () => {
    setIsResetting(true);
    try {
      if (noteId && user) {
        await api.delete(`/api/notes/${encodeURIComponent(noteId)}/quiz/attempt`);
      }
      setSelectedAnswers({});
      setCheckedQuestions({});
      setQuestionFeedback({});
      setServerScore(0);
      setCurrentIndex(0);
      setIsCompleted(false);
      setShowResetModal(false);
      toast.success('All questions in this topic quiz have been reset.');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to reset quiz. Please try again.');
    } finally {
      setIsResetting(false);
    }
  };

  const handleNext = useCallback(async () => {
    if (currentIndex < totalQuestions - 1) {
      setCurrentIndex((prev) => prev + 1);
    } else {
      setIsCompleted(true);
      if (noteId && user) {
        await persistAttempt(selectedAnswers, checkedQuestions, true);
      }
    }
  }, [currentIndex, totalQuestions, noteId, user, persistAttempt, selectedAnswers, checkedQuestions]);

  const handlePrev = useCallback(() => {
    if (currentIndex > 0) {
      setCurrentIndex((prev) => prev - 1);
    }
  }, [currentIndex]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable ||
        showResetModal
      ) {
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }

      const key = e.key.toLowerCase();
      if (e.key === 'Enter') {
        e.preventDefault();
        if (!isChecked && currentSelected.length > 0) {
          handleCheckAnswer();
        } else if (isChecked) {
          handleNext();
        }
        return;
      }

      if (e.key === 'ArrowLeft' && currentIndex > 0) {
        e.preventDefault();
        handlePrev();
        return;
      }
      if (e.key === 'ArrowRight' && currentIndex < totalQuestions - 1) {
        e.preventDefault();
        handleNext();
        return;
      }

      if (key === 'r' && isChecked) {
        e.preventDefault();
        handleResetCurrentQuestion();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    isChecked,
    currentSelected,
    currentQ,
    currentIndex,
    totalQuestions,
    showResetModal,
    handleCheckAnswer,
    handleNext,
    handlePrev,
    handleResetCurrentQuestion,
  ]);

  return {
    currentIndex,
    setCurrentIndex,
    selectedAnswers,
    checkedQuestions,
    isCompleted,
    setIsCompleted,
    isLoadingSaved,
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
    handleConfirmResetEntireQuiz,
    handleNext,
    handlePrev,
  };
}
