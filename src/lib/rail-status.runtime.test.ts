import { describe, it } from 'vitest';
import { railDelayMinutes, railIsCanceled, railPunctualitySummary, railStatusClass, railStatusTooltip, railStatusView } from './rail-status';

function assertEqual(actual: unknown, expected: unknown, message: string) {
  if (actual !== expected) throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
}

export function runRailStatusRuntimeTests() {
  assertEqual(railDelayMinutes({ delay_seconds: 300 }), 5, 'seconds normalize to minutes');
  assertEqual(railDelayMinutes({ delay: 4 }), 4, 'rail status treats normalized UI delay as minutes');
  assertEqual(railDelayMinutes({ delay_min: 2, raw: { delay_seconds: 600 } }), 2, 'explicit delay beats raw diagnostic delay');
  assertEqual(railDelayMinutes({ delay_min: 0 }, { delay_minutes: 7 }), 0, 'explicit zero delay is not overwritten by context');
  assertEqual(railDelayMinutes({ raw: { delay_seconds: 600 } }), 10, 'raw delay is used only when explicit delay is absent');
  assertEqual(railDelayMinutes({}, { delay_minutes: 7 }), 7, 'context delay is used only when source delay is absent');
  assertEqual(railStatusView({ delay_min: 0 }, { delay_minutes: 7 }).shortLabel, 'OP TIJD', 'explicit zero drives visible status');
  assertEqual(railStatusView({ delay_seconds: 900 }).tone, 'severe', '15 minute delay is severe');
  assertEqual(railStatusView({ status: 'cancelled', delay_min: 0 }).tone, 'cancelled', 'cancelled status wins');
  assertEqual(railStatusView({ freshness: 'stale' }).tone, 'stale', 'stale trains get stale status');
  assertEqual(railIsCanceled({ status_label: 'Afgeschaft' }), true, 'Dutch cancellation labels are detected');
  assertEqual(railStatusClass(railStatusView({ delay_min: 4 })).includes('amber'), true, 'delayed class is amber');
  assertEqual(railStatusTooltip(railStatusView({}, { delay_min: 4 })).includes('context'), true, 'context tooltip explains provenance when no source delay exists');

  const punctuality = railPunctualitySummary([
    railStatusView({ delay_min: 0 }),
    railStatusView({ delay_min: 10 }),
    railStatusView({ status: 'cancelled' }),
  ]);
  assertEqual(punctuality.total, 3, 'summary keeps raw live total');
  assertEqual(punctuality.operational, 2, 'cancellations are excluded from punctuality denominator');
  assertEqual(punctuality.pct, 50, 'punctuality is based on operational trains only');
}

describe('rail status helpers', () => {
  it('keep list/detail/status calculations consistent', () => {
    runRailStatusRuntimeTests();
  });
});
