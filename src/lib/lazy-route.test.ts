import { describe, expect, it } from 'vitest';
import { isDynamicImportError } from './lazy-route';

describe('lazy route stale chunk detection', () => {
  it('recognizes browser dynamic import failures from stale deploy chunks', () => {
    expect(isDynamicImportError(new TypeError('Failed to fetch dynamically imported module: http://example/assets/Disruptions-old.js'))).toBe(true);
    expect(isDynamicImportError(new Error('Importing a module script failed.'))).toBe(true);
    expect(isDynamicImportError(new Error('ChunkLoadError: Loading chunk 42 failed.'))).toBe(true);
  });

  it('does not treat ordinary runtime errors as stale chunks', () => {
    expect(isDynamicImportError(new Error('Cannot read properties of undefined'))).toBe(false);
  });
});
