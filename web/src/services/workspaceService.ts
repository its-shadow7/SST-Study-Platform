import { NotificationListResponse } from '@/types/note';
import { ScratchpadData, ScratchpadSummary } from '@/types/scratchpad';
import { api } from './apiClient';

let activeSummaryScope: string | null = null;
let summaryGeneration = 0;
let scratchpadSummaryCache: { scope: string; noteIds: string[]; timestamp: number } | null = null;
let inFlightSummaryRequest: {
  scope: string | null;
  generation: number;
  promise: Promise<string[]>;
} | null = null;
const SUMMARY_TTL_MS = 30 * 1000;

export function setWorkspaceCacheScope(scope: string | null): void {
  if (scope === activeSummaryScope) return;
  activeSummaryScope = scope;
  summaryGeneration += 1;
  scratchpadSummaryCache = null;
  inFlightSummaryRequest = null;
}

export function invalidateScratchpadSummaryCache(): void {
  summaryGeneration += 1;
  scratchpadSummaryCache = null;
  inFlightSummaryRequest = null;
}

export async function fetchScratchpadSummary(): Promise<string[]> {
  const reqScope = activeSummaryScope;
  const reqGen = summaryGeneration;

  if (
    reqScope !== null &&
    scratchpadSummaryCache &&
    scratchpadSummaryCache.scope === reqScope &&
    Date.now() - scratchpadSummaryCache.timestamp < SUMMARY_TTL_MS
  ) {
    return scratchpadSummaryCache.noteIds;
  }

  if (
    inFlightSummaryRequest &&
    inFlightSummaryRequest.scope === reqScope &&
    inFlightSummaryRequest.generation === reqGen
  ) {
    return inFlightSummaryRequest.promise;
  }

  const requestPromise = api
    .get<ScratchpadSummary>('/api/scratchpads/summary')
    .then((data) => {
      const noteIds = data?.note_ids || [];
      if (reqScope !== null && reqGen === summaryGeneration && activeSummaryScope === reqScope) {
        scratchpadSummaryCache = { scope: reqScope, noteIds, timestamp: Date.now() };
      }
      return noteIds;
    })
    .finally(() => {
      if (
        inFlightSummaryRequest &&
        inFlightSummaryRequest.scope === reqScope &&
        inFlightSummaryRequest.generation === reqGen
      ) {
        inFlightSummaryRequest = null;
      }
    });

  inFlightSummaryRequest = {
    scope: reqScope,
    generation: reqGen,
    promise: requestPromise,
  };
  return requestPromise;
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
