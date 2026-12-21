import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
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
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState<number>(0);
  const [isSavingAttempt, setIsSavingAttempt] = useState<boolean>(false);
  const [showResetModal, setShowResetModal] = useState<boolean>(false);
  const [isResetting, setIsResetting] = useState<boolean>(false);

  const activeNoteIdRef = useRef<string | undefined>(noteId);
  const activeLoadIdRef = useRef<number>(0);
  const saveSeqRef = useRef<number>(0);
  const hasLocalInteractionRef = useRef<boolean>(false);
  const quizQuestionsRef = useRef(quiz.questions);
  quizQuestionsRef.current = quiz.questions;

  const totalQuestions = quiz.questions.length;
  const currentQ: QuizQuestion | undefined = quiz.questions[currentIndex] || quiz.questions[0];
  const currentQId = currentQ?.id || '';
  const currentSelected = currentQId ? selectedAnswers[currentQId] || [] : [];
  const isChecked = currentQId ? checkedQuestions[currentQId] || false : false;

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

  const [flaggedQuestions, setFlaggedQuestions] = useState<Record<string, boolean>>({});

  const toggleFlagQuestion = useCallback((qId: string) => {
    setFlaggedQuestions((prev) => ({
      ...prev,
      [qId]: !prev[qId],
    }));
  }, []);

  useEffect(() => {
    activeNoteIdRef.current = noteId;
    hasLocalInteractionRef.current = false;
    const loadId = ++activeLoadIdRef.current;

    // Reset note-specific quiz state immediately when noteId changes so stale
    // answers, feedback, flags, or completion status never carry over to another lecture.
    setCurrentIndex(0);
    setSelectedAnswers({});
    setCheckedQuestions({});
    setQuestionFeedback({});
    setFlaggedQuestions({});
    setServerScore(0);
    setIsCompleted(false);
    setShowResetModal(false);
    setLoadError(null);

    if (!noteId || !user?.user_id) {
      setIsLoadingSaved(false);
      return;
    }

    setIsLoadingSaved(true);
    api
      .get<SavedQuizAttempt>(`/api/notes/${encodeURIComponent(noteId)}/quiz/attempt`)
      .then((attempt) => {
        if (activeLoadIdRef.current !== loadId || activeNoteIdRef.current !== noteId || !attempt) {
          return;
        }

        const savedAnswers = attempt.selected_answers || {};
        const savedChecked = attempt.checked_questions || {};
        const savedCompleted = Boolean(attempt.is_completed);

        // Preserve any answer selections the student made while the initial GET was still in flight
        setSelectedAnswers((prev) => ({ ...savedAnswers, ...prev }));
        setCheckedQuestions((prev) => ({ ...savedChecked, ...prev }));
        setQuestionFeedback((prev) => ({ ...(attempt.question_feedback || {}), ...prev }));
        if (!hasLocalInteractionRef.current) {
          setServerScore(attempt.score ?? 0);
          setIsCompleted(savedCompleted);

          if (!savedCompleted) {
            const firstUncheckedIdx = quizQuestionsRef.current.findIndex((q) => !savedChecked[q.id]);
            if (firstUncheckedIdx >= 0) {
              setCurrentIndex(firstUncheckedIdx);
            }
          }
        }
        setLoadError(null);
      })
      .catch((err) => {
        if (activeLoadIdRef.current !== loadId) return;
        console.warn('Could not load saved quiz attempt from server:', err);
        setLoadError('Could not load saved quiz progress.');
      })
      .finally(() => {
        if (activeLoadIdRef.current === loadId) {
          setIsLoadingSaved(false);
        }
      });

    return () => {
      activeLoadIdRef.current += 1;
    };
  }, [noteId, user?.user_id, reloadNonce]);

  const retryLoadAttempt = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  const persistAttempt = useCallback(
    async (
      newAnswers: Record<string, string[]>,
      newChecked: Record<string, boolean>,
      newCompleted: boolean
    ): Promise<SavedQuizAttempt | null> => {
      if (!noteId || !user) return null;
      const targetNoteId = noteId;
      const saveSeq = ++saveSeqRef.current;

      setIsSavingAttempt(true);
      try {
        const res = await api.put<SavedQuizAttempt>(
          `/api/notes/${encodeURIComponent(targetNoteId)}/quiz/attempt`,
          {
            selected_answers: newAnswers,
            checked_questions: newChecked,
            is_completed: newCompleted,
          }
        );
        if (
          activeNoteIdRef.current === targetNoteId &&
          saveSeqRef.current === saveSeq &&
          res &&
          typeof res === 'object'
        ) {
          setSelectedAnswers(res.selected_answers ?? newAnswers);
          setCheckedQuestions(res.checked_questions ?? newChecked);
          setQuestionFeedback(res.question_feedback || {});
          setServerScore(res.score ?? 0);
          setIsCompleted(Boolean(res.is_completed ?? newCompleted));
        }
        return res;
      } catch (err: any) {
        if (activeNoteIdRef.current === targetNoteId && saveSeqRef.current === saveSeq) {
          console.error('Failed to sync quiz attempt to database:', err);
          toast.error(err?.message || 'Failed to check answer. Please try again.');
        }
        return null;
      } finally {
        if (activeNoteIdRef.current === targetNoteId && saveSeqRef.current === saveSeq) {
          setIsSavingAttempt(false);
        }
      }
    },
    [noteId, user]
  );

  const handleSelectOption = (optId: string) => {
    if (!currentQ || isChecked || isSavingAttempt) return;
    hasLocalInteractionRef.current = true;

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
    if (!currentQ || currentSelected.length === 0 || isSavingAttempt) return;
    hasLocalInteractionRef.current = true;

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
    currentQ,
    currentSelected.length,
    isSavingAttempt,
    checkedQuestions,
    noteId,
    user,
    persistAttempt,
    selectedAnswers,
    isCompleted,
  ]);

  const handleResetCurrentQuestion = useCallback(async () => {
    if (!currentQ || isSavingAttempt) return;
    hasLocalInteractionRef.current = true;
    const prevAnswers = selectedAnswers;
    const prevChecked = checkedQuestions;
    const prevFeedback = questionFeedback;
    const prevCompleted = isCompleted;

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
      const saved = await persistAttempt(updatedAnswers, nextChecked, false);
      if (!saved) {
        setSelectedAnswers(prevAnswers);
        setCheckedQuestions(prevChecked);
        setQuestionFeedback(prevFeedback);
        setIsCompleted(prevCompleted);
        return;
      }
    }
    toast.info(`Question ${currentIndex + 1} reset. You can try again.`);
  }, [
    currentQ,
    isSavingAttempt,
    checkedQuestions,
    questionFeedback,
    isCompleted,
    selectedAnswers,
    noteId,
    user,
    persistAttempt,
    currentIndex,
  ]);

  const handleRetryIncorrect = useCallback(async () => {
    if (isSavingAttempt) return;
    hasLocalInteractionRef.current = true;
    const incorrectIds = quiz.questions
      .filter((q) => !isQuestionCorrect(q.id))
      .map((q) => q.id);

    if (incorrectIds.length === 0) return;

    const prevAnswers = selectedAnswers;
    const prevChecked = checkedQuestions;
    const prevFeedback = questionFeedback;
    const prevCompleted = isCompleted;
    const prevIndex = currentIndex;

    const updatedAnswers = { ...selectedAnswers };
    const nextChecked = { ...checkedQuestions };
    const nextFeedback = { ...questionFeedback };

    incorrectIds.forEach((qid) => {
      delete updatedAnswers[qid];
      delete nextChecked[qid];
      delete nextFeedback[qid];
    });

    setSelectedAnswers(updatedAnswers);
    setCheckedQuestions(nextChecked);
    setQuestionFeedback(nextFeedback);
    setIsCompleted(false);

    const firstIncorrectIdx = quiz.questions.findIndex((q) => incorrectIds.includes(q.id));
    if (firstIncorrectIdx >= 0) {
      setCurrentIndex(firstIncorrectIdx);
    }

    if (noteId && user) {
      const saved = await persistAttempt(updatedAnswers, nextChecked, false);
      if (!saved) {
        setSelectedAnswers(prevAnswers);
        setCheckedQuestions(prevChecked);
        setQuestionFeedback(prevFeedback);
        setIsCompleted(prevCompleted);
        setCurrentIndex(prevIndex);
        return;
      }
    }
    toast.info(`Reset ${incorrectIds.length} incorrect question${incorrectIds.length === 1 ? '' : 's'} for retry.`);
  }, [
    isSavingAttempt,
    quiz.questions,
    isQuestionCorrect,
    selectedAnswers,
    checkedQuestions,
    questionFeedback,
    isCompleted,
    currentIndex,
    noteId,
    user,
    persistAttempt,
  ]);

  const handleConfirmResetEntireQuiz = async () => {
    const targetNoteId = noteId;
    hasLocalInteractionRef.current = true;
    setIsResetting(true);
    try {
      if (targetNoteId && user) {
        await api.delete(`/api/notes/${encodeURIComponent(targetNoteId)}/quiz/attempt`);
      }
      if (activeNoteIdRef.current !== targetNoteId) return;
      setSelectedAnswers({});
      setCheckedQuestions({});
      setQuestionFeedback({});
      setFlaggedQuestions({});
      setServerScore(0);
      setCurrentIndex(0);
      setIsCompleted(false);
      setShowResetModal(false);
      toast.success('All questions in this topic quiz have been reset.');
    } catch (err: any) {
      if (activeNoteIdRef.current === targetNoteId) {
        toast.error(err?.message || 'Failed to reset quiz. Please try again.');
      }
    } finally {
      if (activeNoteIdRef.current === targetNoteId) {
        setIsResetting(false);
      }
    }
  };

  const handleNext = useCallback(async () => {
    if (isSavingAttempt) return;
    if (currentIndex < totalQuestions - 1) {
      setCurrentIndex((prev) => prev + 1);
    } else {
      setIsCompleted(true);
      if (noteId && user) {
        const saved = await persistAttempt(selectedAnswers, checkedQuestions, true);
        if (!saved) {
          setIsCompleted(false);
        }
      }
    }
  }, [isSavingAttempt, currentIndex, totalQuestions, noteId, user, persistAttempt, selectedAnswers, checkedQuestions]);

  const handlePrev = useCallback(() => {
    if (currentIndex > 0) {
      setCurrentIndex((prev) => prev - 1);
    }
  }, [currentIndex]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (isCompleted || !currentQ || showResetModal) {
        return;
      }
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }

      const key = e.key.toLowerCase();
      if (e.key === 'Enter') {
        if (target && target.closest('button, a, [role="button"], summary')) {
          return;
        }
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
    isCompleted,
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
  };
}
