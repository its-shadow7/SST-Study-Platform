import { NotificationListResponse } from '@/types/note';
import { ScratchpadData, ScratchpadSummary } from '@/types/scratchpad';
import { api } from './apiClient';

let scratchpadSummaryCache: { noteIds: string[]; timestamp: number } | null = null;
const SUMMARY_TTL_MS = 30 * 1000;

export function invalidateScratchpadSummaryCache(): void {
  scratchpadSummaryCache = null;
}

export async function fetchScratchpadSummary(): Promise<string[]> {
  if (scratchpadSummaryCache && Date.now() - scratchpadSummaryCache.timestamp < SUMMARY_TTL_MS) {
    return scratchpadSummaryCache.noteIds;
  }
  const data = await api.get<ScratchpadSummary>('/api/scratchpads/summary');
  const noteIds = data?.note_ids || [];
  scratchpadSummaryCache = { noteIds, timestamp: Date.now() };
  return noteIds;
}

export async function fetchScratchpad(noteId: string): Promise<ScratchpadData> {
  return api.get<ScratchpadData>(`/api/notes/${encodeURIComponent(noteId)}/scratchpad`);
}

export async function saveScratchpad(noteId: string, content: string): Promise<ScratchpadData> {
  const res = await api.put<ScratchpadData>(
    `/api/notes/${encodeURIComponent(noteId)}/scratchpad`,
    { content }
  );
  invalidateScratchpadSummaryCache();
  return res;
}

export async function fetchNotifications(): Promise<NotificationListResponse> {
  return api.get<NotificationListResponse>('/api/notifications');
}

export async function markNotificationRead(notifId: string): Promise<void> {
  await api.patch(`/api/notifications/${encodeURIComponent(notifId)}/read`);
}

export async function markAllNotificationsRead(): Promise<void> {
  await api.post('/api/notifications/mark-all-read');
}
