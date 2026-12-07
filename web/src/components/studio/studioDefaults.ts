import { Note, NoteSection, QuizQuestion } from '@/types/note';

export const DEFAULT_NOTE_STATE: Note = {
  schema_version: 1,
  note_id: '',
  term: 'Term 5',
  subject_code: 'CML',
  topic_title: '',
  tags: [],
  learning_objectives: [''],
  summary: '',
  key_takeaways: [''],
  sections: [
    {
      section_id: 'sec-01',
      heading: 'Introduction',
      body: 'Write lecture content here using Markdown and LaTeX ($x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}$).',
      citations: [],
    },
  ],
  quiz: {
    title: 'Topic Comprehension Quiz',
    description: 'Comprehensive quiz covering the key concepts in this lecture.',
    estimated_minutes: 15,
    questions: [
      {
        id: 'q-01',
        type: 'single_choice',
        question: 'What is the primary objective of this lecture?',
        options: [
          { id: 'opt-1', text: 'Option A: Foundation theory' },
          { id: 'opt-2', text: 'Option B: Applied architecture' },
          { id: 'opt-3', text: 'Option C: Empirical verification' },
          { id: 'opt-4', text: 'Option D: Scalability optimizations' },
        ],
        correctOptionIds: ['opt-1'],
        explanation: 'Option A is correct because the foundational theory forms the core of this module.',
        difficulty: 'medium',
        subtopic: 'Theory',
      },
    ],
  },
  last_updated: new Date().toISOString(),
  approval_status: 'approved',
};

export function createDefaultNoteState(): Note {
  return {
    ...DEFAULT_NOTE_STATE,
    tags: [...DEFAULT_NOTE_STATE.tags],
    learning_objectives: [...DEFAULT_NOTE_STATE.learning_objectives],
    key_takeaways: [...DEFAULT_NOTE_STATE.key_takeaways],
    sections: DEFAULT_NOTE_STATE.sections.map((s) => ({
      ...s,
      citations: s.citations ? [...s.citations] : [],
    })),
    quiz: DEFAULT_NOTE_STATE.quiz
      ? {
          ...DEFAULT_NOTE_STATE.quiz,
          questions: DEFAULT_NOTE_STATE.quiz.questions.map((q) => ({
            ...q,
            options: q.options.map((o) => ({ ...o })),
            correctOptionIds: q.correctOptionIds ? [...q.correctOptionIds] : [],
          })),
        }
      : undefined,
    last_updated: new Date().toISOString(),
  };
}

export function createBlankSection(indexOneBased: number): NoteSection {
  return {
    section_id: `sec-${String(indexOneBased).padStart(2, '0')}`,
    heading: `Section ${indexOneBased}`,
    body: '',
    citations: [],
  };
}

export function createBlankQuestion(indexOneBased: number): QuizQuestion {
  return {
    id: `q-${String(indexOneBased).padStart(2, '0')}`,
    type: 'single_choice',
    question: 'New question prompt with math support',
    options: [
      { id: 'opt-1', text: 'Option A' },
      { id: 'opt-2', text: 'Option B' },
    ],
    correctOptionIds: ['opt-1'],
    explanation: 'Explanation for correct choice.',
    difficulty: 'medium',
    subtopic: 'General',
  };
}

export function normalizeLoadedNote(data: Note): Note {
  const normalized = { ...data };
  if (Array.isArray(normalized.quiz)) {
    normalized.quiz = {
      title: `${normalized.topic_title || 'Lecture'} Quiz`,
      description: 'Topic evaluation',
      estimated_minutes: 15,
      questions: normalized.quiz as any,
    };
  } else if (!normalized.quiz) {
    normalized.quiz = {
      title: 'Topic Quiz',
      description: 'Comprehension questions',
      estimated_minutes: 15,
      questions: [],
    };
  }
  return normalized;
}
