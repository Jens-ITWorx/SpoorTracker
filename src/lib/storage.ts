const memoryFallback = new Map<string, string>();
const MAX_MEMORY_FALLBACK_ITEMS = 80;
const MAX_STORAGE_KEY_LENGTH = 160;
let cachedStorage: Storage | null | undefined;

function storageAvailable(): Storage | null {
  if (cachedStorage !== undefined) return cachedStorage;
  if (typeof window === 'undefined') {
    cachedStorage = null;
    return cachedStorage;
  }
  try {
    const storage = window.localStorage;
    const probe = '__spoor_storage_probe__';
    storage.setItem(probe, '1');
    storage.removeItem(probe);
    cachedStorage = storage;
    return cachedStorage;
  } catch {
    cachedStorage = null;
    return cachedStorage;
  }
}

function normalizeStorageKey(key: string): string {
  return String(key || '').trim().slice(0, MAX_STORAGE_KEY_LENGTH);
}

function rememberInMemory(key: string, value: string): void {
  if (memoryFallback.has(key)) memoryFallback.delete(key);
  memoryFallback.set(key, value);
  while (memoryFallback.size > MAX_MEMORY_FALLBACK_ITEMS) {
    const oldest = memoryFallback.keys().next().value;
    if (!oldest) break;
    memoryFallback.delete(oldest);
  }
}

export function safeGetLocalStorage(key: string): string | null {
  const safeKey = normalizeStorageKey(key);
  if (!safeKey) return null;
  const storage = storageAvailable();
  if (!storage) return memoryFallback.get(safeKey) ?? null;
  try {
    return storage.getItem(safeKey);
  } catch {
    return memoryFallback.get(safeKey) ?? null;
  }
}

export function safeSetLocalStorage(key: string, value: string): boolean {
  const safeKey = normalizeStorageKey(key);
  if (!safeKey) return false;
  const storage = storageAvailable();
  rememberInMemory(safeKey, value);
  if (!storage) return false;
  try {
    storage.setItem(safeKey, value);
    return true;
  } catch {
    return false;
  }
}

export function safeRemoveLocalStorage(key: string): boolean {
  const safeKey = normalizeStorageKey(key);
  if (!safeKey) return false;
  memoryFallback.delete(safeKey);
  const storage = storageAvailable();
  if (!storage) return false;
  try {
    storage.removeItem(safeKey);
    return true;
  } catch {
    return false;
  }
}

export function safeGetJsonLocalStorage<T>(key: string, fallback: T): T {
  const raw = safeGetLocalStorage(key);
  if (!raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    safeRemoveLocalStorage(key);
    return fallback;
  }
}

export function safeSetJsonLocalStorage(key: string, value: unknown): boolean {
  try {
    return safeSetLocalStorage(key, JSON.stringify(value));
  } catch {
    return false;
  }
}
