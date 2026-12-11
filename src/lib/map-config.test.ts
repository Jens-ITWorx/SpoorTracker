import { describe, expect, it } from 'vitest';
import {
  DEFAULT_MAP_ATTRIBUTION_TEXT,
  DEFAULT_MAP_ATTRIBUTION_URL,
  DEFAULT_MAP_TILE_URL,
  resolveMapConfig,
  safeMapTileUrl,
} from './map-config';

describe('map configuration', () => {
  it('uses the attributed OpenStreetMap defaults when no override is supplied', () => {
    expect(resolveMapConfig({})).toEqual({
      tileUrl: DEFAULT_MAP_TILE_URL,
      attributionText: DEFAULT_MAP_ATTRIBUTION_TEXT,
      attributionUrl: DEFAULT_MAP_ATTRIBUTION_URL,
    });
  });

  it.each([
    '//tiles.example.invalid/{z}/{x}/{y}.png',
    '/\\tiles.example.invalid/{z}/{x}/{y}.png',
    'http://tiles.example.invalid/{z}/{x}/{y}.png',
    'javascript:alert(1)',
    'https://tiles.example.invalid/<script>',
  ])('rejects unsafe tile URL %s', (value) => {
    expect(safeMapTileUrl(value)).toBe(DEFAULT_MAP_TILE_URL);
  });

  it('accepts a complete custom provider and attribution override', () => {
    expect(resolveMapConfig({
      VITE_MAP_TILE_URL: 'https://tiles.example.invalid/{z}/{x}/{y}.png',
      VITE_MAP_ATTRIBUTION_TEXT: 'Example Maps',
      VITE_MAP_ATTRIBUTION_URL: 'https://example.invalid/terms',
    })).toEqual({
      tileUrl: 'https://tiles.example.invalid/{z}/{x}/{y}.png',
      attributionText: 'Example Maps',
      attributionUrl: 'https://example.invalid/terms',
    });
  });

  it('accepts and canonicalizes a valid root attribution URL', () => {
    expect(resolveMapConfig({
      VITE_MAP_TILE_URL: 'https://tiles.example.invalid/{z}/{x}/{y}.png',
      VITE_MAP_ATTRIBUTION_TEXT: 'Example Maps',
      VITE_MAP_ATTRIBUTION_URL: 'https://example.invalid',
    }).attributionUrl).toBe('https://example.invalid/');
  });

  it('fails closed when a provider override omits attribution', () => {
    expect(() => resolveMapConfig({
      VITE_MAP_TILE_URL: 'https://tiles.example.invalid/{z}/{x}/{y}.png',
    })).toThrow(/must set .* together/i);
  });
});
