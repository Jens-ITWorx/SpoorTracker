/**
 * Diff-gebaseerde synchronisatie van live-map-markers.
 *
 * Vroeger werd bij elke feed-update (REST elke 10 s, WebSocket elke 5 s) de hele
 * laag geleegd en werden honderden divIcon-markers opnieuw gebouwd. Hier blijft
 * elke marker bestaan zolang zijn sleutel bestaat; alleen positie, icoon en
 * tooltip worden bijgewerkt als ze echt veranderd zijn.
 */

export type MarkerSpec = {
  key: string;
  kind: 'train' | 'cluster';
  id: string;
  lat: number;
  lon: number;
  iconHtml: string;
  iconSize: number;
  tooltip: string;
  /** Toegankelijke naam op het focusbare Leaflet-element (Enter opent de trein). */
  ariaLabel?: string;
};

type LeafletLike = {
  divIcon: (options: { className: string; html: string; iconSize: [number, number]; iconAnchor: [number, number] }) => unknown;
  marker: (latlng: [number, number], options: { icon: unknown }) => LeafletMarkerLike;
  DomEvent: { stopPropagation: (event: unknown) => void };
};

type LeafletMarkerLike = {
  on: (event: string, handler: (event: unknown) => void) => LeafletMarkerLike;
  bindTooltip: (content: string) => LeafletMarkerLike;
  setTooltipContent: (content: string) => LeafletMarkerLike;
  setLatLng: (latlng: [number, number]) => LeafletMarkerLike;
  setIcon: (icon: unknown) => LeafletMarkerLike;
  addTo: (layer: unknown) => LeafletMarkerLike;
  getElement?: () => HTMLElement | undefined;
};

type LayerLike = { removeLayer: (marker: unknown) => unknown };

export type MarkerCacheEntry = {
  marker: LeafletMarkerLike;
  spec: MarkerSpec;
};

export type MarkerCache = Map<string, MarkerCacheEntry>;

// Meest recente click-callback per marker; WeakMap zodat verwijderde markers
// geen referenties vasthouden.
const onClickRef = new WeakMap<MarkerCacheEntry, (spec: MarkerSpec) => void>();

export type MarkerSyncStats = { created: number; moved: number; restyled: number; removed: number; kept: number };

function makeIcon(L: LeafletLike, spec: MarkerSpec) {
  return L.divIcon({
    className: '',
    html: spec.iconHtml,
    iconSize: [spec.iconSize, spec.iconSize],
    iconAnchor: [spec.iconSize / 2, spec.iconSize / 2],
  });
}

// Leaflet maakt het icoon-element zelf focusbaar (tabindex=0, role=button) en
// vuurt 'click' bij Enter. Het icoon zelf mag dus geen tweede tab-stop hebben;
// alleen de naam moet op dat buitenste element staan.
function applyAriaLabel(marker: LeafletMarkerLike, label: string | undefined) {
  const element = marker.getElement?.();
  if (!element) return;
  if (label) element.setAttribute('aria-label', label);
  else element.removeAttribute('aria-label');
}

/**
 * Breng `layer` in lijn met `specs`. `onClick` krijgt de actuele spec van de
 * marker (niet die van het aanmaakmoment), zodat click-handlers nooit met
 * verouderde posities of callbacks werken.
 */
export function syncMarkers(
  L: LeafletLike,
  layer: LayerLike,
  cache: MarkerCache,
  specs: MarkerSpec[],
  onClick: (spec: MarkerSpec) => void,
): MarkerSyncStats {
  const stats: MarkerSyncStats = { created: 0, moved: 0, restyled: 0, removed: 0, kept: 0 };
  const seen = new Set<string>();

  for (const spec of specs) {
    if (seen.has(spec.key)) continue;
    seen.add(spec.key);
    const entry = cache.get(spec.key);

    if (!entry) {
      const created: MarkerCacheEntry = {
        marker: L.marker([spec.lat, spec.lon], { icon: makeIcon(L, spec) }),
        spec,
      };
      created.marker
        .on('click', (event: unknown) => {
          L.DomEvent.stopPropagation(event);
          onClickRef.get(created)?.(created.spec);
        })
        .bindTooltip(spec.tooltip)
        .addTo(layer);
      applyAriaLabel(created.marker, spec.ariaLabel);
      onClickRef.set(created, onClick);
      cache.set(spec.key, created);
      stats.created += 1;
      continue;
    }

    const previous = entry.spec;
    let changed = false;
    if (previous.lat !== spec.lat || previous.lon !== spec.lon) {
      entry.marker.setLatLng([spec.lat, spec.lon]);
      stats.moved += 1;
      changed = true;
    }
    if (previous.iconHtml !== spec.iconHtml || previous.iconSize !== spec.iconSize) {
      entry.marker.setIcon(makeIcon(L, spec));
      stats.restyled += 1;
      changed = true;
    }
    if (previous.tooltip !== spec.tooltip) {
      entry.marker.setTooltipContent(spec.tooltip);
      changed = true;
    }
    if (previous.ariaLabel !== spec.ariaLabel || changed) applyAriaLabel(entry.marker, spec.ariaLabel);
    if (!changed) stats.kept += 1;
    entry.spec = spec;
    onClickRef.set(entry, onClick);
  }

  for (const [key, entry] of cache) {
    if (seen.has(key)) continue;
    layer.removeLayer(entry.marker);
    cache.delete(key);
    stats.removed += 1;
  }
  return stats;
}

/** Verwijder alle markers (laag verborgen of kaart afgebroken). */
export function clearMarkers(layer: LayerLike | null, cache: MarkerCache): void {
  if (layer) {
    for (const entry of cache.values()) layer.removeLayer(entry.marker);
  }
  cache.clear();
}

/**
 * Pollinterval voor /api/map/live. Die feed bepaalt welke treinen er zijn; de
 * WebSocket (elke 5 s) werkt bestaande markers bij. Met open WebSocket volstaat
 * dus een veiligheidspoll, die wel onder de stale-drempel van 60 s moet blijven.
 */
export const LIVE_MAP_SAFETY_POLL_MS = 30_000;

export function liveMapSnapshotIntervalMs({ fullPage, websocketOpen }: { fullPage: boolean; websocketOpen: boolean }): number {
  if (websocketOpen) return LIVE_MAP_SAFETY_POLL_MS;
  return fullPage ? 10_000 : 20_000;
}
