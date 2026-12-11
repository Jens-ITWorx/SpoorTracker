/** Welke treinen staan binnen het kaartbeeld, en in welke volgorde tonen we ze? */
export type ViewBounds = { south: number; west: number; north: number; east: number };
export type InViewSort = 'delay' | 'name';

export type InViewTrain = {
  id: string;
  label: string;
  destination: string;
  delayMinutes: number;
  severe: boolean;
  lat: number;
  lon: number;
};

export const IN_VIEW_LIMIT = 60;

export function boundsContain(bounds: ViewBounds, lat: number, lon: number): boolean {
  return lat >= bounds.south && lat <= bounds.north && lon >= bounds.west && lon <= bounds.east;
}

export function selectTrainsInView(
  trains: InViewTrain[],
  bounds: ViewBounds | null,
  sort: InViewSort,
  limit = IN_VIEW_LIMIT,
): { items: InViewTrain[]; total: number } {
  const visible = bounds
    ? trains.filter((t) => Number.isFinite(t.lat) && Number.isFinite(t.lon) && boundsContain(bounds, t.lat, t.lon))
    : [];
  const byName = (a: InViewTrain, b: InViewTrain) => a.label.localeCompare(b.label, 'nl', { numeric: true });
  visible.sort(sort === 'delay'
    ? (a, b) => b.delayMinutes - a.delayMinutes || byName(a, b)
    : byName);
  return { items: visible.slice(0, limit), total: visible.length };
}
