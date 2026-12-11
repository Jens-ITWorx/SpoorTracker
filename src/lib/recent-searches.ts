import { safeGetJsonLocalStorage, safeSetJsonLocalStorage } from '@/lib/storage';

const RECENT_SEARCHES_KEY = 'spoortracker-recent-searches-v1';
const MAX_RECENT_SEARCHES = 8;

export function normalizeRecentSearch(value: unknown): string {
  return String(value ?? '').trim().replace(/\s+/g, ' ').slice(0, 96);
}

export function getRecentSearches(): string[] {
  const values = safeGetJsonLocalStorage<string[]>(RECENT_SEARCHES_KEY, []);
  if (!Array.isArray(values)) return [];
  const seen = new Set<string>();
  return values
    .map(normalizeRecentSearch)
    .filter((value) => {
      const key = value.toLowerCase();
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, MAX_RECENT_SEARCHES);
}

export function rememberSearch(value: unknown): string[] {
  const normalized = normalizeRecentSearch(value);
  if (normalized.length < 2) return getRecentSearches();
  const next = [normalized, ...getRecentSearches().filter((item) => item.toLowerCase() !== normalized.toLowerCase())].slice(0, MAX_RECENT_SEARCHES);
  safeSetJsonLocalStorage(RECENT_SEARCHES_KEY, next);
  return next;
}

export function clearRecentSearches(): void {
  safeSetJsonLocalStorage(RECENT_SEARCHES_KEY, []);
}
