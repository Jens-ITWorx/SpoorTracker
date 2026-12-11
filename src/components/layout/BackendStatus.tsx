import React, { useState, useEffect } from 'react';
import { WifiOff, RefreshCw, ChevronDown, ChevronUp, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useBackendStatus } from '@/api/hooks';
import { useQueryClient } from '@tanstack/react-query';
import { formatBelgianTimeFromEpoch } from '@/lib/time';
import { tr } from "@/lib/phrases";

const configuredApiBase = import.meta.env.VITE_API_BASE || '';
const configuredProxyTarget = import.meta.env.VITE_PROXY_TARGET || '';
const backendTarget = configuredApiBase || configuredProxyTarget || 'relative /api via current host';
const healthTarget = configuredApiBase
  ? `${configuredApiBase.replace(/\/$/, '')}/health`
  : '/health';

export function BackendStatus() {
  const { offline, checking, lastSeen } = useBackendStatus();
  const qc = useQueryClient();
  const [dismissed, setDismissed] = useState(false);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    if (!offline) setDismissed(false);
  }, [offline]);

  if (!offline || dismissed) return null;

  const lastSeenStr = lastSeen ? formatBelgianTimeFromEpoch(lastSeen.getTime(), '') : null;

  return (
    <section
      role="status"
      aria-live="polite"
      className={cn(
        'fixed bottom-24 right-3 z-50 lg:bottom-3 w-[calc(100%-1.5rem)] max-w-sm rounded-2xl border text-slate-800',
        'border-slate-200 bg-white shadow-[0_18px_40px_rgba(15,23,42,0.12)]',
        'dark:border-slate-700 dark:bg-slate-900 dark:text-white dark:shadow-[0_22px_48px_rgba(2,6,23,0.45)]',
        'transition-all duration-300'
      )}
    >
      <div className="flex items-start gap-3 p-4">
        <div className="mt-0.5 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-xl bg-amber-500/15 dark:bg-amber-500/20">
          <WifiOff size={15} className="text-amber-500 dark:text-amber-400" />
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-semibold text-slate-800 dark:text-white">Backend offline</p>
            <div className="flex items-center gap-1.5">
              <button type="button"
                onClick={() => qc.refetchQueries({ type: 'active' })}
                disabled={checking}
                title={tr("Opnieuw proberen")}
                aria-label={tr("Backend opnieuw controleren")}
                className="rounded-md p-1 transition-colors hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                <RefreshCw size={12} className={cn('text-slate-400', checking && 'animate-spin')} />
              </button>
              <button type="button"
                onClick={() => setExpanded((e) => !e)}
                aria-label={expanded ? tr('Backenddetails verbergen') : tr('Backenddetails tonen')}
                aria-expanded={expanded}
                className="rounded-md p-1 transition-colors hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                {expanded ? <ChevronDown size={12} className="text-slate-400" /> : <ChevronUp size={12} className="text-slate-400" />}
              </button>
              <button type="button"
                onClick={() => setDismissed(true)}
                aria-label={tr("Melding sluiten")}
                className="rounded-md p-1 text-xs text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-700 dark:hover:text-white"
              >
                <X size={12} />
              </button>
            </div>
          </div>

          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            De frontend kan de spoortracker-backend niet bereiken.
            {lastSeenStr && ` Laatst gezien om ${lastSeenStr}.`}
          </p>

          {expanded && (
            <div className="mt-3 space-y-1.5 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">
              <p className="mb-1 font-semibold text-slate-700 dark:text-slate-200">{tr("Controleer deze backend-opzet:")}</p>
              <p>1. Unraid-container: <code className="text-emerald-500 dark:text-emerald-400">spoortracker-backend</code></p>
              <p>2. Backend target: <code className="text-blue-500 dark:text-blue-400">{backendTarget}</code></p>
              <p>3. Health endpoint: <code className="text-blue-500 dark:text-blue-400">{healthTarget}</code></p>
              <p>4. Vite proxyt <code className="text-blue-500 dark:text-blue-400">/api</code>, <code className="text-blue-500 dark:text-blue-400">/health</code> en <code className="text-blue-500 dark:text-blue-400">/ws</code> door</p>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
