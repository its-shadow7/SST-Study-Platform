import { NoteIndexItem } from '@/types/note';

export interface RecentLectureEntry {
  note_id: string;
  topic_title: string;
  subject_code: string;
  term: string;
  term_number?: number;
  opened_at: string;
}

const MAX_RECENT = 8;

function getStorageKey(userId: string): string {
  return `sst_recent_lectures_${userId}`;
}

export function getRecentLectures(userId: string | undefined): RecentLectureEntry[] {
  if (!userId) return [];
  try {
    const raw = localStorage.getItem(getStorageKey(userId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is RecentLectureEntry =>
        Boolean(item && typeof item.note_id === 'string' && typeof item.topic_title === 'string')
    );
  } catch {
    return [];
  }
}

export function recordRecentLecture(
  userId: string | undefined,
  note: Pick<NoteIndexItem, 'note_id' | 'topic_title' | 'subject_code' | 'term' | 'term_number'>
): void {
  if (!userId || !note?.note_id) return;
  try {
    const existing = getRecentLectures(userId).filter((item) => item.note_id !== note.note_id);
    const next: RecentLectureEntry[] = [
      {
        note_id: note.note_id,
        topic_title: note.topic_title,
        subject_code: note.subject_code,
        term: note.term,
        term_number: note.term_number,
        opened_at: new Date().toISOString(),
      },
      ...existing,
    ].slice(0, MAX_RECENT);
    localStorage.setItem(getStorageKey(userId), JSON.stringify(next));
  } catch {
    // Ignore storage quota or private browsing errors
  }
}
