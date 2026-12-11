import React, { lazy } from 'react';

type LazyRouteModule = { default: React.ComponentType };
type LazyRouteImporter = () => Promise<LazyRouteModule>;

const STALE_CHUNK_RELOAD_KEY = 'spoortracker:stale-chunk-reload-attempted';

export function isDynamicImportError(error: unknown): boolean {
  const name = error instanceof Error ? error.name : '';
  const message = error instanceof Error ? error.message : String(error || '');
  const text = `${name} ${message}`.toLowerCase();
  return (
    text.includes('failed to fetch dynamically imported module') ||
    text.includes('importing a module script failed') ||
    text.includes('error loading dynamically imported module') ||
    text.includes('chunkloaderror') ||
    text.includes('loading chunk') ||
    text.includes('modulepreload')
  );
}

async function clearSpoorTrackerCaches(): Promise<void> {
  if (typeof window === 'undefined') return;

  try {
    const registrations = await navigator.serviceWorker?.getRegistrations?.();
    await Promise.all((registrations || []).map((registration) => registration.update().catch(() => undefined)));
  } catch {
    // Best-effort only: the hard reload below is the actual recovery path.
  }

  try {
    if (!('caches' in window)) return;
    const keys = await window.caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith('spoortracker-')).map((key) => window.caches.delete(key)));
  } catch {
    // Cache Storage can be blocked in private browsing; ignore and reload.
  }
}

export async function recoverFromDynamicImportError(error: unknown): Promise<never> {
  if (!isDynamicImportError(error) || typeof window === 'undefined') throw error;

  try {
    if (window.sessionStorage.getItem(STALE_CHUNK_RELOAD_KEY) === '1') throw error;
    window.sessionStorage.setItem(STALE_CHUNK_RELOAD_KEY, '1');
  } catch {
    // If sessionStorage is unavailable, still try one direct reload.
  }

  await clearSpoorTrackerCaches();
  window.location.reload();

  return new Promise<never>(() => undefined);
}

export function markDynamicImportHealthy(): void {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.removeItem(STALE_CHUNK_RELOAD_KEY);
  } catch {
    // Storage is optional for this guard.
  }
}

export function lazyRoute(importer: LazyRouteImporter): React.LazyExoticComponent<React.ComponentType> {
  return lazy(() => importer()
    .then((module) => {
      markDynamicImportHealthy();
      return module;
    })
    .catch(recoverFromDynamicImportError));
}
