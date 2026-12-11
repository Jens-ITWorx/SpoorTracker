export const DEFAULT_MAP_TILE_URL = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
export const DEFAULT_MAP_ATTRIBUTION_TEXT = 'OpenStreetMap contributors';
export const DEFAULT_MAP_ATTRIBUTION_URL = 'https://www.openstreetmap.org/copyright';

export type MapEnvironment = Record<string, unknown>;

export interface MapConfig {
  tileUrl: string;
  attributionText: string;
  attributionUrl: string;
}

function hasUnsafeUrlCharacters(value: string): boolean {
  return Array.from(value).some((character) => {
    const codePoint = character.codePointAt(0) ?? 0;
    return codePoint <= 0x1f
      || codePoint === 0x7f
      || character.trim() === ''
      || '\\"\'<>'.includes(character);
  });
}

export function safeMapTileUrl(value: unknown): string {
  const candidate = String(value ?? '').trim();
  if (!candidate) return DEFAULT_MAP_TILE_URL;
  if (hasUnsafeUrlCharacters(candidate)) return DEFAULT_MAP_TILE_URL;

  if (candidate.startsWith('/')) {
    return candidate.startsWith('//') ? DEFAULT_MAP_TILE_URL : candidate;
  }

  return candidate.startsWith('https://') ? candidate : DEFAULT_MAP_TILE_URL;
}

function normalizeSafeAttributionUrl(value: unknown): string | null {
  const candidate = String(value ?? '').trim();
  if (!candidate || hasUnsafeUrlCharacters(candidate)) return null;

  try {
    const parsed = new URL(candidate);
    return parsed.protocol === 'https:' && !parsed.username && !parsed.password
      ? parsed.toString()
      : null;
  } catch {
    return null;
  }
}

export function safeMapAttributionUrl(value: unknown): string {
  return normalizeSafeAttributionUrl(value) ?? DEFAULT_MAP_ATTRIBUTION_URL;
}

export function resolveMapConfig(environment: MapEnvironment): MapConfig {
  const suppliedTileUrl = String(environment.VITE_MAP_TILE_URL ?? '').trim();
  const suppliedAttributionText = String(environment.VITE_MAP_ATTRIBUTION_TEXT ?? '').trim();
  const suppliedAttributionUrl = String(environment.VITE_MAP_ATTRIBUTION_URL ?? '').trim();
  const suppliedValues = [suppliedTileUrl, suppliedAttributionText, suppliedAttributionUrl];
  const hasAnyOverride = suppliedValues.some(Boolean);
  const hasCompleteOverride = suppliedValues.every(Boolean);

  if (hasAnyOverride && !hasCompleteOverride) {
    throw new Error(
      'Map configuration must set VITE_MAP_TILE_URL, VITE_MAP_ATTRIBUTION_TEXT and VITE_MAP_ATTRIBUTION_URL together.',
    );
  }

  const tileUrl = safeMapTileUrl(suppliedTileUrl);
  const normalizedAttributionUrl = normalizeSafeAttributionUrl(suppliedAttributionUrl);
  const attributionUrl = normalizedAttributionUrl ?? DEFAULT_MAP_ATTRIBUTION_URL;
  if (hasCompleteOverride && tileUrl !== suppliedTileUrl) {
    throw new Error('VITE_MAP_TILE_URL must be an HTTPS or safe same-origin URL without whitespace or backslashes.');
  }
  if (hasCompleteOverride && normalizedAttributionUrl === null) {
    throw new Error('VITE_MAP_ATTRIBUTION_URL must be an HTTPS URL without embedded credentials.');
  }

  return {
    tileUrl,
    attributionText: suppliedAttributionText || DEFAULT_MAP_ATTRIBUTION_TEXT,
    attributionUrl,
  };
}
