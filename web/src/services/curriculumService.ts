import { useEffect, useState } from 'react';
import { api } from './apiClient';

export interface CurriculumConfig {
  total_terms: number;
  terms_per_year: number;
  academic_start_month: number;
  allowed_domain: string;
  allow_dev_mock_login?: boolean;
}

export const DEFAULT_CURRICULUM_CONFIG: CurriculumConfig = {
  total_terms: 16,
  terms_per_year: 4,
  academic_start_month: 7,
  allowed_domain: 'sst.scaler.com',
  allow_dev_mock_login: false,
};

let cachedConfig: CurriculumConfig | null = null;
let inflightPromise: Promise<CurriculumConfig> | null = null;

export async function fetchCurriculumConfig(): Promise<CurriculumConfig> {
  if (cachedConfig) return cachedConfig;
  if (inflightPromise) return inflightPromise;

  inflightPromise = api
    .get<Partial<CurriculumConfig>>('/api/curriculum/config')
    .then((data) => {
      if (
        data &&
        typeof data.total_terms === 'number' &&
        typeof data.terms_per_year === 'number' &&
        typeof data.allowed_domain === 'string'
      ) {
        cachedConfig = {
          total_terms: data.total_terms,
          terms_per_year: data.terms_per_year,
          academic_start_month:
            typeof data.academic_start_month === 'number' ? data.academic_start_month : 7,
          allowed_domain: data.allowed_domain || 'sst.scaler.com',
          allow_dev_mock_login: Boolean(data.allow_dev_mock_login),
        };
        return cachedConfig;
      }
      return DEFAULT_CURRICULUM_CONFIG;
    })
    .catch(() => DEFAULT_CURRICULUM_CONFIG)
    .finally(() => {
      inflightPromise = null;
    });

  return inflightPromise;
}

export function useCurriculumConfig(): CurriculumConfig {
  const [config, setConfig] = useState<CurriculumConfig>(
    () => cachedConfig ?? DEFAULT_CURRICULUM_CONFIG
  );

  useEffect(() => {
    if (cachedConfig) {
      setConfig(cachedConfig);
      return;
    }
    let mounted = true;
    void fetchCurriculumConfig().then((resolved) => {
      if (mounted) setConfig(resolved);
    });
    return () => {
      mounted = false;
    };
  }, []);

  return config;
}
