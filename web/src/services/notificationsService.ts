import { api } from './apiClient';
import { NotificationListResponse } from '../types/note';

export async function fetchNotifications(): Promise<NotificationListResponse> {
  return api.get<NotificationListResponse>('/api/notifications');
}

export async function markNotificationRead(notifId: string): Promise<void> {
  await api.patch(`/api/notifications/${encodeURIComponent(notifId)}/read`);
}

export async function markAllNotificationsRead(): Promise<void> {
  await api.post('/api/notifications/mark-all-read');
}
