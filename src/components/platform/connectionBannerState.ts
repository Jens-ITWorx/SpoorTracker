/** Wanneer verdient de gebruiker een globale melding dat data niet live is? */
export type ConnectionBannerKind = 'offline' | 'stale' | null;

export type RealtimeStatus =
  | 'idle' | 'connecting' | 'open' | 'polling' | 'stale' | 'offline' | 'closed' | 'error';

/** Na zoveel stilte zonder bruikbare update tonen we "verouderd". */
export const STALE_AFTER_MS = 60_000;

export function connectionBannerKind({
  online,
  status,
  lastUpdate,
  now,
}: {
  online: boolean;
  status: RealtimeStatus;
  lastUpdate: number | null;
  now: number;
}): ConnectionBannerKind {
  if (!online) return 'offline';
  // Geen actieve realtime-consument (idle/closed) of een gezonde feed: niets melden.
  if (status !== 'stale' && status !== 'offline' && status !== 'error') return null;
  // Korte haperingen (reconnect, één mislukte poll) niet meteen melden.
  if (lastUpdate !== null && now - lastUpdate < STALE_AFTER_MS) return null;
  return 'stale';
}
