import { PublicUserProfile } from '@/types/note';
import { api } from './apiClient';

const PROFILE_TTL_MS = 60 * 1000;
const profileCache = new Map<string, { data: PublicUserProfile; timestamp: number }>();
const inflightProfiles = new Map<string, Promise<PublicUserProfile>>();

export function clearUserProfileCache(username?: string): void {
  if (username) {
    profileCache.delete(username.trim().toLowerCase());
  } else {
    profileCache.clear();
  }
}

export async function fetchPublicUserProfile(username: string): Promise<PublicUserProfile> {
  const clean = username.trim().toLowerCase();
  const cached = profileCache.get(clean);
  if (cached && Date.now() - cached.timestamp < PROFILE_TTL_MS) {
    return cached.data;
  }

  const existing = inflightProfiles.get(clean);
  if (existing) return existing;

  const req = api
    .get<PublicUserProfile>(`/api/users/${encodeURIComponent(clean)}/profile`)
    .then((data) => {
      profileCache.set(clean, { data, timestamp: Date.now() });
      return data;
    })
    .finally(() => {
      inflightProfiles.delete(clean);
    });

  inflightProfiles.set(clean, req);
  return req;
}
