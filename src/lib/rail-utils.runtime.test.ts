import { describe, it } from 'vitest';
import { getNetworkHealth } from './rail-utils';
import type { Train } from '@/types/rail';

function train(status: string, canceled = false): Train {
  return {
    id: status,
    trainNum: status,
    type: 'IC',
    from: 'A',
    to: 'B',
    direction: 'B',
    platform: '1',
    delay: 0,
    canceled,
    time: '12:00',
    status,
    lat: 50.85,
    lon: 4.35,
    occupancy: 'Unknown',
    active: true,
  };
}

describe('rail utility helpers', () => {
  it('excludes cancellations from network health denominators', () => {
    const health = getNetworkHealth([
      train('On Time'),
      train('Delayed'),
      train('Cancelled', true),
    ]);

    if (health !== 50) throw new Error(`expected 50, got ${health}`);
  });

  it('treats all-cancelled or empty samples as non-operationally healthy', () => {
    if (getNetworkHealth([]) !== 100) throw new Error('empty samples should not produce NaN');
    if (getNetworkHealth([train('cancelled', true)]) !== 100) throw new Error('cancelled-only samples should not lower punctuality');
  });
});
