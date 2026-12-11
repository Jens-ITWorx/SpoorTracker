import { describe, expect, it, vi } from 'vitest';
import {
  clearMarkers,
  LIVE_MAP_SAFETY_POLL_MS,
  liveMapSnapshotIntervalMs,
  syncMarkers,
  type MarkerCache,
  type MarkerSpec,
} from './liveMapMarkers';

function fakeLeaflet() {
  const created: FakeMarker[] = [];
  class FakeMarker {
    latlng: [number, number];
    icon: { html: string };
    tooltip = '';
    handlers: Record<string, (e: unknown) => void> = {};
    setLatLng = vi.fn((latlng: [number, number]) => { this.latlng = latlng; return this; });
    setIcon = vi.fn((icon: { html: string }) => { this.icon = icon; return this; });
    setTooltipContent = vi.fn((content: string) => { this.tooltip = content; return this; });
    constructor(latlng: [number, number], icon: { html: string }) {
      this.latlng = latlng;
      this.icon = icon;
    }
    element = { attrs: {} as Record<string, string>, setAttribute(k: string, v: string) { this.attrs[k] = v; }, removeAttribute(k: string) { delete this.attrs[k]; } };
    getElement() { return this.element as unknown as HTMLElement; }
    on(event: string, handler: (e: unknown) => void) { this.handlers[event] = handler; return this; }
    bindTooltip(content: string) { this.tooltip = content; return this; }
    addTo() { return this; }
  }
  const L = {
    divIcon: vi.fn((options: { html: string }) => ({ html: options.html })),
    marker: vi.fn((latlng: [number, number], options: { icon: { html: string } }) => {
      const marker = new FakeMarker(latlng, options.icon);
      created.push(marker);
      return marker;
    }),
    DomEvent: { stopPropagation: vi.fn() },
  };
  const layer = { removeLayer: vi.fn() };
  return { L, layer, created };
}

const spec = (id: string, overrides: Partial<MarkerSpec> = {}): MarkerSpec => ({
  key: `train:${id}`, kind: 'train', id, lat: 50.8, lon: 4.3,
  iconHtml: `<div>${id}</div>`, iconSize: 30, tooltip: `IC ${id}`, ...overrides,
});

describe('syncMarkers', () => {
  it('keeps existing markers and only touches what changed', () => {
    const { L, layer, created } = fakeLeaflet();
    const cache: MarkerCache = new Map();
    syncMarkers(L, layer, cache, [spec('1'), spec('2'), spec('3')], vi.fn());
    expect(created).toHaveLength(3);

    const stats = syncMarkers(L, layer, cache, [
      spec('1'),                                  // ongewijzigd
      spec('2', { lat: 50.9 }),                    // verplaatst
      spec('3', { iconHtml: '<div>late</div>' }), // nieuwe stijl
      spec('4'),                                  // nieuw
    ], vi.fn());

    expect(stats).toEqual({ created: 1, moved: 1, restyled: 1, removed: 0, kept: 1 });
    expect(created).toHaveLength(4);                // geen herbouw van 1-3
    expect(created[1].setLatLng).toHaveBeenCalledWith([50.9, 4.3]);
    expect(created[0].setIcon).not.toHaveBeenCalled();
    expect(created[2].setIcon).toHaveBeenCalledTimes(1);
  });

  it('removes markers whose train disappeared', () => {
    const { L, layer, created } = fakeLeaflet();
    const cache: MarkerCache = new Map();
    syncMarkers(L, layer, cache, [spec('1'), spec('2')], vi.fn());
    const stats = syncMarkers(L, layer, cache, [spec('2')], vi.fn());
    expect(stats.removed).toBe(1);
    expect(layer.removeLayer).toHaveBeenCalledWith(created[0]);
    expect([...cache.keys()]).toEqual(['train:2']);
  });

  it('click handlers see the latest spec and callback, not the creation-time ones', () => {
    const { L, layer, created } = fakeLeaflet();
    const cache: MarkerCache = new Map();
    const first = vi.fn();
    const latest = vi.fn();
    syncMarkers(L, layer, cache, [spec('1')], first);
    syncMarkers(L, layer, cache, [spec('1', { lat: 51.0 })], latest);
    created[0].handlers.click({});
    expect(first).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledWith(expect.objectContaining({ id: '1', lat: 51.0 }));
  });

  it('zet de toegankelijke naam op het focusbare Leaflet-element en werkt hem bij', () => {
    const { L, layer, created } = fakeLeaflet();
    const cache: MarkerCache = new Map();
    syncMarkers(L, layer, cache, [spec('1', { ariaLabel: 'IC 1 -> Gent' })], vi.fn());
    expect(created[0].element.attrs['aria-label']).toBe('IC 1 -> Gent');
    syncMarkers(L, layer, cache, [spec('1', { ariaLabel: 'IC 1 -> Gent, +5 min' })], vi.fn());
    expect(created[0].element.attrs['aria-label']).toBe('IC 1 -> Gent, +5 min');
  });

  it('clearMarkers empties layer and cache', () => {
    const { L, layer } = fakeLeaflet();
    const cache: MarkerCache = new Map();
    syncMarkers(L, layer, cache, [spec('1'), spec('2')], vi.fn());
    clearMarkers(layer, cache);
    expect(layer.removeLayer).toHaveBeenCalledTimes(2);
    expect(cache.size).toBe(0);
  });
});

describe('liveMapSnapshotIntervalMs', () => {
  it('uses a slow safety poll while the websocket is open, below the 60 s stale threshold', () => {
    expect(liveMapSnapshotIntervalMs({ fullPage: true, websocketOpen: true })).toBe(LIVE_MAP_SAFETY_POLL_MS);
    expect(LIVE_MAP_SAFETY_POLL_MS).toBeLessThan(60_000);
    expect(liveMapSnapshotIntervalMs({ fullPage: true, websocketOpen: false })).toBe(10_000);
    expect(liveMapSnapshotIntervalMs({ fullPage: false, websocketOpen: false })).toBe(20_000);
  });
});
