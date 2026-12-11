import { describe, expect, it } from 'vitest';
import { belgianDateTimeToEpochMs, formatBelgianDateInput, formatBelgianTimeFromEpoch, formatBelgianTimeInput, parseDisplayTimeForToday } from './time';

describe('Belgian time helpers', () => {
  it('formats UTC timestamps with Brussels daylight saving time', () => {
    expect(formatBelgianTimeFromEpoch(Date.parse('2026-06-08T12:00:00Z'))).toBe('14:00');
    expect(formatBelgianTimeFromEpoch(Date.parse('2026-12-08T12:00:00Z'))).toBe('13:00');
  });

  it('converts Belgian date/time inputs to stable UTC epochs', () => {
    const summer = belgianDateTimeToEpochMs('2026-06-08', '14:00');
    const winter = belgianDateTimeToEpochMs('2026-12-08', '13:00');

    expect(summer).toBe(Date.parse('2026-06-08T12:00:00Z'));
    expect(winter).toBe(Date.parse('2026-12-08T12:00:00Z'));
  });

  it('formats date inputs in the Belgian calendar day', () => {
    expect(formatBelgianDateInput(new Date('2026-06-07T22:30:00Z'))).toBe('2026-06-08');
  });
});


  it('formats time inputs in the Belgian clock', () => {
    expect(formatBelgianTimeInput(new Date('2026-06-08T22:30:00Z'))).toBe('00:30');
  });

  it('parses display HH:mm strings in the Belgian day instead of a fixed offset', () => {
    expect(parseDisplayTimeForToday('14:00', new Date('2026-06-08T11:00:00Z'))).toBe(Date.parse('2026-06-08T12:00:00Z'));
    expect(parseDisplayTimeForToday('13:00', new Date('2026-12-08T11:00:00Z'))).toBe(Date.parse('2026-12-08T12:00:00Z'));
  });
