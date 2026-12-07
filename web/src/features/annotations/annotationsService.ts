import { api } from '@/services/apiClient';
import { HighlightColor } from '@sst/lecture-bridge';

export type { HighlightColor };

export interface AnnotationItem {
  id: string;
  user_id: string;
  lecture_id: string;
  source_type: 'html_package' | 'legacy_json';
  section_id: string;
  block_id: string;
  selected_text: string;
  prefix: string;
  suffix: string;
  start_offset: number;
  end_offset: number;
  content_version: number;
  color: HighlightColor;
  note: string;
  tags: string[];
  collection_id?: string | null;
  status: 'anchored' | 'detached';
  created_at: string;
  updated_at: string;
}

export interface AnnotationListResponse {
  items: AnnotationItem[];
  total: number | null;
  limit: number;
  offset: number;
  has_more: boolean;
  next_cursor?: string | null;
}

export interface AnnotationCollection {
  id: string;
  user_id: string;
  name: string;
  description: string;
  created_at: string;
}

export interface CreateAnnotationPayload {
  lecture_id: string;
  source_type?: 'html_package' | 'legacy_json';
  section_id: string;
  block_id: string;
  selected_text: string;
  prefix: string;
  suffix: string;
  start_offset: number;
  end_offset: number;
  content_version: number;
  color: HighlightColor;
  note?: string;
  tags?: string[];
  collection_id?: string | null;
}

export interface UpdateAnnotationPayload {
  color?: HighlightColor;
  note?: string;
  tags?: string[];
  collection_id?: string | null;
  status?: 'anchored' | 'detached';
}

export interface ListAnnotationsFilters {
  q?: string;
  lecture_id?: string;
  color?: HighlightColor;
  tag?: string;
  collection_id?: string;
  status?: 'anchored' | 'detached';
  has_note?: boolean;
  sort?: 'newest' | 'oldest';
  limit?: number;
  offset?: number;
  cursor?: string;
}

export async function fetchAnnotations(
  filters: ListAnnotationsFilters = {}
): Promise<AnnotationListResponse> {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== '') {
      params.set(key, String(val));
    }
  });
  const qs = params.toString();
  return api.get<AnnotationListResponse>(`/api/annotations${qs ? `?${qs}` : ''}`);
}

export async function fetchLectureAnnotations(
  noteId: string,
  options: { limit?: number; cursor?: string } = {}
): Promise<AnnotationListResponse> {
  const params = new URLSearchParams();
  if (options.limit) params.set('limit', String(options.limit));
  if (options.cursor) params.set('cursor', options.cursor);
  const qs = params.toString();
  return api.get<AnnotationListResponse>(
    `/api/notes/${encodeURIComponent(noteId)}/annotations${qs ? `?${qs}` : ''}`
  );
}

export async function fetchAllLectureAnnotations(
  noteId: string,
  maxPages = 5
): Promise<AnnotationItem[]> {
  const all: AnnotationItem[] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;

  for (let page = 0; page < maxPages; page += 1) {
    const res = await fetchLectureAnnotations(noteId, { limit: 100, cursor });
    for (const item of res.items || []) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        all.push(item);
      }
    }
    if (!res.has_more || !res.next_cursor) {
      break;
    }
    cursor = res.next_cursor;
  }
  return all;
}

export async function createAnnotation(payload: CreateAnnotationPayload): Promise<AnnotationItem> {
  return api.post<AnnotationItem>('/api/annotations', payload);
}

export async function updateAnnotation(
  annotationId: string,
  updates: UpdateAnnotationPayload
): Promise<AnnotationItem> {
  return api.patch<AnnotationItem>(
    `/api/annotations/${encodeURIComponent(annotationId)}`,
    updates
  );
}

export async function deleteAnnotation(annotationId: string): Promise<void> {
  await api.delete(`/api/annotations/${encodeURIComponent(annotationId)}`);
}

export async function fetchAnnotationCollections(): Promise<{
  collections: AnnotationCollection[];
}> {
  return api.get<{ collections: AnnotationCollection[] }>('/api/annotation-collections');
}

export async function createAnnotationCollection(
  name: string,
  description = ''
): Promise<AnnotationCollection> {
  return api.post<AnnotationCollection>('/api/annotation-collections', { name, description });
}

export async function deleteAnnotationCollection(collectionId: string): Promise<void> {
  await api.delete(`/api/annotation-collections/${encodeURIComponent(collectionId)}`);
}
