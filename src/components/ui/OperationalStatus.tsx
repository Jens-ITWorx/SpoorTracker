import type React from 'react';
import { AlertTriangle, ArrowRight, CheckCircle2, Clock, Info, Loader2, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { tr } from "@/lib/phrases";

export type OperationalTone = 'ok' | 'info' | 'warning' | 'critical' | 'loading';

type OperationalAction = {
  label: string;
  onClick: () => void;
  icon?: React.ElementType;
  variant?: 'default' | 'outline' | 'ghost';
};

const toneStyles: Record<OperationalTone, string> = {
  ok: 'border-emerald-100 bg-emerald-50/80 text-emerald-800 dark:border-emerald-900/40 dark:bg-emerald-900/15 dark:text-emerald-100',
  info: 'border-blue-100 bg-blue-50/80 text-blue-800 dark:border-blue-900/40 dark:bg-blue-900/15 dark:text-blue-100',
  warning: 'border-amber-100 bg-amber-50/85 text-amber-800 dark:border-amber-900/40 dark:bg-amber-900/15 dark:text-amber-100',
  critical: 'border-rose-100 bg-rose-50/85 text-rose-800 dark:border-rose-900/40 dark:bg-rose-900/15 dark:text-rose-100',
  loading: 'border-slate-100 bg-slate-50/85 text-slate-700 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-200',
};

const iconStyles: Record<OperationalTone, string> = {
  ok: 'bg-emerald-100 text-emerald-600 dark:bg-emerald-900/35 dark:text-emerald-200',
  info: 'bg-blue-100 text-blue-600 dark:bg-blue-900/35 dark:text-blue-200',
  warning: 'bg-amber-100 text-amber-700 dark:bg-amber-900/35 dark:text-amber-200',
  critical: 'bg-rose-100 text-rose-600 dark:bg-rose-900/35 dark:text-rose-200',
  loading: 'bg-white text-blue-600 dark:bg-slate-950 dark:text-blue-300',
};

function defaultIcon(tone: OperationalTone) {
  if (tone === 'ok') return CheckCircle2;
  if (tone === 'warning') return AlertTriangle;
  if (tone === 'critical') return AlertTriangle;
  if (tone === 'loading') return Loader2;
  return Info;
}

export function OperationalStatus({
  tone = 'info',
  title,
  description,
  details,
  actions = [],
  icon,
  compact = false,
  className,
  role,
}: {
  tone?: OperationalTone;
  title: string;
  description?: string;
  details?: string[];
  actions?: OperationalAction[];
  icon?: React.ElementType;
  compact?: boolean;
  className?: string;
  role?: 'alert' | 'status';
}) {
  const Icon = icon || defaultIcon(tone);
  return (
    <section
      role={role}
      className={cn(
        'rounded-xl border shadow-sm',
        toneStyles[tone],
        compact ? 'p-3' : 'p-4',
        className,
      )}
    >
      <div className="flex min-w-0 items-start gap-3">
        <div className={cn('mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl', iconStyles[tone])}>
          <Icon size={18} className={cn(tone === 'loading' && 'animate-spin')} />
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-black text-slate-950 dark:text-white">{title}</h3>
          {description && <p className="mt-1 text-sm font-semibold leading-relaxed opacity-80">{description}</p>}
          {details && details.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {details.map((detail) => (
                <span key={detail} className="rounded-full bg-white/70 px-2 py-1 text-[10px] font-black uppercase tracking-[0.08em] text-slate-600 ring-1 ring-black/5 dark:bg-slate-950/35 dark:text-slate-200">
                  {detail}
                </span>
              ))}
            </div>
          )}
          {actions.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {actions.map((action, index) => {
                const ActionIcon = action.icon || ArrowRight;
                return (
                  <Button
                    key={`${action.label}-${index}`}
                    type="button"
                    size="sm"
                    variant={action.variant || (index === 0 ? 'default' : 'outline')}
                    onClick={action.onClick}
                    className={cn('h-8 rounded-xl text-xs font-black', index === 0 && 'bg-blue-600 text-white hover:bg-blue-700')}
                  >
                    <ActionIcon size={14} className="mr-1.5" />
                    {action.label}
                  </Button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

export function SourceQualityStrip({
  items,
  className,
}: {
  items: Array<{ label: string; value: string | number; tone?: OperationalTone }>;
  className?: string;
}) {
  return (
    <div className={cn('grid gap-2 sm:grid-cols-2 xl:grid-cols-4', className)}>
      {items.map((item) => (
        <div key={item.label} className={cn('rounded-xl border bg-white px-3 py-2 shadow-sm dark:bg-slate-900', item.tone ? toneStyles[item.tone] : 'border-slate-100 dark:border-slate-800')}>
          <p className="text-[10px] font-black uppercase tracking-[0.08em] opacity-65">{item.label}</p>
          <p className="mt-0.5 truncate text-sm font-black">{item.value}</p>
        </div>
      ))}
    </div>
  );
}

export function AuthStatePanel({
  loading,
  authenticated,
  onSignIn,
  className,
}: {
  loading: boolean;
  authenticated: boolean;
  onSignIn: () => void;
  className?: string;
}) {
  if (loading) {
    return (
      <OperationalStatus
        tone="loading"
        title={tr("Sessie controleren")}
        description={tr("We controleren of persoonlijke functies beschikbaar zijn.")}
        compact
        className={className}
      />
    );
  }
  if (authenticated) return null;
  return (
    <OperationalStatus
      tone="info"
      icon={ShieldCheck}
      title={tr("Persoonlijke functies zijn beschikbaar na aanmelden")}
      description={tr("Je kan SpoorTracker als gast gebruiken. Meld je aan voor opgeslagen ritten, favorieten, route-alerts en persoonlijke rapporten.")}
      details={['Gastmodus', tr('Geen nationale data als persoonlijke fallback')]}
      actions={[{ label: 'Aanmelden', onClick: onSignIn }]}
      className={className}
    />
  );
}
