import { describe, expect, it } from 'vitest';
import { selectTrainsInView, type InViewTrain, type ViewBounds } from './trainsInView';

const t = (id: string, lat: number, lon: number, delayMinutes = 0): InViewTrain => ({
  id, label: id, destination: '', delayMinutes, severe: delayMinutes >= 15, lat, lon,
});
const brussels: ViewBounds = { south: 50.7, west: 4.2, north: 51.0, east: 4.5 };

describe('selectTrainsInView', () => {
  const trains = [t('IC 10', 50.85, 4.35, 3), t('IC 9', 50.8, 4.3, 12), t('L 2', 50.9, 4.4), t('IC 1', 51.2, 4.4, 30)];

  it('houdt alleen treinen binnen het kaartbeeld', () => {
    const { items, total } = selectTrainsInView(trains, brussels, 'name');
    expect(total).toBe(3);
    expect(items.map((x) => x.id)).toEqual(['IC 9', 'IC 10', 'L 2']); // numeriek gesorteerd
  });

  it('sorteert op vertraging, hoogste eerst', () => {
    expect(selectTrainsInView(trains, brussels, 'delay').items.map((x) => x.id)).toEqual(['IC 9', 'IC 10', 'L 2']);
  });

  it('begrenst de lijst maar telt alles', () => {
    const { items, total } = selectTrainsInView(trains, brussels, 'delay', 2);
    expect(items).toHaveLength(2);
    expect(total).toBe(3);
  });

  it('toont niets zolang de kaart nog geen beeld heeft', () => {
    expect(selectTrainsInView(trains, null, 'delay')).toEqual({ items: [], total: 0 });
  });
});
