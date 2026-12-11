import { useEffect, useState } from 'react';
import { CloudOff, WifiOff } from 'lucide-react';

import { useRealtime } from '@/hooks/useRealtime';
import { tr } from '@/lib/phrases';
import { connectionBannerKind } from './connectionBannerState';

function useBrowserOnline() {
  const [online, setOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine));
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener('online', update);
    window.addEventListener('offline', update);
    return () => {
      window.removeEventListener('online', update);
      window.removeEventListener('offline', update);
    };
  }, []);
  return online;
}

function useNow(intervalMs: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/**
 * Globale melding in de app-shell. Leest de gedeelde realtime-status zonder
 * zelf een verbinding te openen (`enabled: false`): alleen pagina's die live
 * data tonen, starten de feed.
 */
export function ConnectionBanner() {
  const online = useBrowserOnline();
  const { status, lastUpdate } = useRealtime({ enabled: false });
  const now = useNow(15_000);
  const kind = connectionBannerKind({ online, status, lastUpdate, now });
  if (!kind) return null;

  const Icon = kind === 'offline' ? WifiOff : CloudOff;
  const message = kind === 'offline'
    ? tr('Je bent offline. Je ziet de laatst geladen gegevens.')
    : tr('Live-updates zijn onderbroken. Posities en vertragingen kunnen verouderd zijn.');

  return (
    <div
      role="status"
      aria-live="polite"
      data-connection-banner={kind}
      className="flex shrink-0 items-center gap-2 border-b border-warning/40 bg-warning/15 px-4 py-2 text-sm font-semibold text-foreground"
    >
      <Icon size={16} aria-hidden="true" className="shrink-0 text-warning" />
      <span>{message}</span>
    </div>
  );
}
