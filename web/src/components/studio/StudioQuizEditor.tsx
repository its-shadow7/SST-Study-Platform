import React from 'react';
import { HelpCircle, Plus, Trash2 } from 'lucide-react';
import { Note, QuizQuestion } from '@/types/note';

interface StudioQuizEditorProps {
  questionsList: QuizQuestion[];
  activeQuestionIdx: number;
  onSelectQuestion: (idx: number) => void;
  onAddQuestion: () => void;
  onRemoveQuestion: (idx: number) => void;
  onUpdateNote: React.Dispatch<React.SetStateAction<Note>>;
}

export const StudioQuizEditor: React.FC<StudioQuizEditorProps> = ({
  questionsList,
  activeQuestionIdx,
  onSelectQuestion,
  onAddQuestion,
  onRemoveQuestion,
  onUpdateNote,
}) => {
  const activeQuestion = questionsList[activeQuestionIdx];

  const updateActiveQuestion = (updater: (q: QuizQuestion) => QuizQuestion) => {
    onUpdateNote((prev) => {
      const currentQuestions = prev.quiz?.questions || [];
      const updated = currentQuestions.map((q, idx) =>
        idx === activeQuestionIdx ? updater(q) : q
      );
      return {
        ...prev,
        quiz: { ...(prev.quiz || { questions: [] }), questions: updated } as any,
      };
    });
  };

  return (
    <section className="bg-white dark:bg-[#0e0e11] border border-zinc-200 dark:border-white/[0.08] rounded-xl p-5 space-y-4 shadow-sm dark:shadow-none">
      <div className="flex items-center justify-between border-b border-zinc-100 dark:border-white/[0.06] pb-2">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
          <HelpCircle className="w-3.5 h-3.5" />
          <span>Topic Quiz ({questionsList.length} Questions)</span>
        </div>
        <button
          onClick={onAddQuestion}
          className="flex items-center gap-1 text-xs text-blue-600 dark:text-blue-400 hover:text-blue-700 dark:hover:text-blue-300 font-medium py-1 px-2.5 rounded-lg border border-blue-500/20 bg-blue-500/10 transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
          <span>Add Question</span>
        </button>
      </div>

      {questionsList.length > 0 && (
        <div className="flex gap-1.5 overflow-x-auto pb-1 text-xs">
          {questionsList.map((q, idx) => (
            <button
              key={q.id || idx}
              onClick={() => onSelectQuestion(idx)}
              className={`px-3 py-1.5 rounded-lg border font-medium transition-colors ${
                activeQuestionIdx === idx
                  ? 'bg-blue-600 text-white border-blue-600'
                  : 'bg-zinc-50 dark:bg-white/[0.02] border-zinc-200 dark:border-white/10 text-zinc-600 dark:text-zinc-400 hover:bg-zinc-100 dark:hover:bg-white/5'
              }`}
            >
              Q{idx + 1}
            </button>
          ))}
        </div>
      )}

      {activeQuestion && (
        <div className="space-y-4 pt-1">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label
                htmlFor="studio-quiz-type"
                className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
              >
                Question Type
              </label>
              <select
                id="studio-quiz-type"
                value={activeQuestion.type}
                onChange={(e) => {
                  const nextType = e.target.value as 'single_choice' | 'multiple_choice';
                  updateActiveQuestion((q) => ({
                    ...q,
                    type: nextType,
                    correctOptionIds:
                      nextType === 'single_choice' && (q.correctOptionIds?.length || 0) > 1
                        ? [q.correctOptionIds![0]]
                        : q.correctOptionIds,
                  }));
                }}
                className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
              >
                <option value="single_choice">Single Choice</option>
                <option value="multiple_choice">Multiple Choice</option>
              </select>
            </div>
            <div>
              <label
                htmlFor="studio-quiz-difficulty"
                className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
              >
                Difficulty
              </label>
              <select
                id="studio-quiz-difficulty"
                value={activeQuestion.difficulty}
                onChange={(e) =>
                  updateActiveQuestion((q) => ({
                    ...q,
                    difficulty: e.target.value as 'easy' | 'medium' | 'hard',
                  }))
                }
                className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
              >
                <option value="easy">Easy</option>
                <option value="medium">Medium</option>
                <option value="hard">Hard</option>
              </select>
            </div>
            <div>
              <label
                htmlFor="studio-quiz-subtopic"
                className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
              >
                Subtopic
              </label>
              <input
                id="studio-quiz-subtopic"
                type="text"
                value={activeQuestion.subtopic || ''}
                onChange={(e) =>
                  updateActiveQuestion((q) => ({
                    ...q,
                    subtopic: e.target.value || null,
                  }))
                }
                placeholder="e.g. Routing Convergence"
                className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
              />
            </div>
          </div>

          <div className="flex items-center justify-between gap-3">
            <div className="flex-1">
              <label
                htmlFor="studio-quiz-prompt"
                className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
              >
                Question Prompt
              </label>
              <textarea
                id="studio-quiz-prompt"
                rows={2}
                value={activeQuestion.question}
                onChange={(e) => updateActiveQuestion((q) => ({ ...q, question: e.target.value }))}
                placeholder="What is the mathematical formulation of..."
                className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
              />
            </div>
            <button
              type="button"
              onClick={() => onRemoveQuestion(activeQuestionIdx)}
              aria-label="Delete question"
              className="p-1.5 rounded-lg text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/20 border border-zinc-200 dark:border-white/10 self-start mt-6"
              title="Delete question"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="space-y-2">
            <span className="block text-xs font-medium text-zinc-700 dark:text-zinc-300">
              {activeQuestion.type === 'multiple_choice'
                ? 'Answer Options (Check all Correct Answers)'
                : 'Answer Options (Select the Radio for Correct Answer)'}
            </span>
            {activeQuestion.options.map((opt, oIdx) => {
              const isCorrect = activeQuestion.correctOptionIds?.includes(opt.id) ?? false;
              const isMulti = activeQuestion.type === 'multiple_choice';
              return (
                <div key={opt.id || oIdx} className="flex items-center gap-2">
                  <input
                    type={isMulti ? 'checkbox' : 'radio'}
                    name={`correct-${activeQuestion.id}`}
                    aria-label={`Mark option ${opt.id} as correct`}
                    checked={isCorrect}
                    onChange={() =>
                      updateActiveQuestion((q) => {
                        if (q.type === 'multiple_choice') {
                          const cur = new Set(q.correctOptionIds || []);
                          if (cur.has(opt.id)) {
                            cur.delete(opt.id);
                          } else {
                            cur.add(opt.id);
                          }
                          return { ...q, correctOptionIds: Array.from(cur) };
                        }
                        return { ...q, correctOptionIds: [opt.id] };
                      })
                    }
                    className="accent-blue-600 w-4 h-4"
                  />
                  <span className="text-xs font-mono text-zinc-500 dark:text-zinc-400 w-8">
                    {opt.id}:
                  </span>
                  <input
                    type="text"
                    aria-label={`Option ${opt.id} text`}
                    value={opt.text}
                    onChange={(e) =>
                      updateActiveQuestion((q) => ({
                        ...q,
                        options: q.options.map((item, idx) =>
                          idx === oIdx ? { ...item, text: e.target.value } : item
                        ),
                      }))
                    }
                    className="flex-1 text-xs px-3 py-1.5 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
                  />
                </div>
              );
            })}
          </div>

          <div>
            <label
              htmlFor="studio-quiz-explanation"
              className="block text-xs font-medium text-zinc-700 dark:text-zinc-300 mb-1"
            >
              Explanation
            </label>
            <textarea
              id="studio-quiz-explanation"
              rows={2}
              value={activeQuestion.explanation || ''}
              onChange={(e) =>
                updateActiveQuestion((q) => ({ ...q, explanation: e.target.value }))
              }
              placeholder="Detailed explanation of the correct choice..."
              className="w-full text-xs px-3 py-2 rounded-lg bg-white dark:bg-[#141418] border border-zinc-200 dark:border-white/10 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
            />
          </div>
        </div>
      )}
    </section>
  );
};
