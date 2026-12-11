import * as React from "react";
import { AlertTriangle, CheckCircle2, CircleHelp, Database, Loader2, Search, ShieldAlert } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { OperationalStatus, type OperationalTone } from "@/components/ui/OperationalStatus";
import { cn } from "@/lib/utils";
import { tr } from "@/lib/phrases";

export type PlatformTone = "success" | "warning" | "danger" | "stale" | "diagnostic" | "info";

const toneClasses: Record<PlatformTone, string> = {
  success: "border-success/20 bg-success/10 text-success",
  warning: "border-warning/25 bg-warning/10 text-warning",
  danger: "border-danger/25 bg-danger/10 text-danger",
  stale: "border-stale/25 bg-stale/10 text-stale",
  diagnostic: "border-diagnostic/25 bg-diagnostic/10 text-diagnostic",
  info: "border-primary/20 bg-primary/10 text-primary",
};

const toneIcons = {
  success: CheckCircle2,
  warning: AlertTriangle,
  danger: ShieldAlert,
  stale: CircleHelp,
  diagnostic: Database,
  info: CircleHelp,
} satisfies Record<PlatformTone, React.ElementType>;

export function PageHeader({
  eyebrow,
  eyebrowIcon: EyebrowIcon,
  title,
  description,
  actions,
  className,
}: {
  eyebrow?: React.ReactNode;
  eyebrowIcon?: React.ElementType;
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("spoor-page-header", className)}>
      <div className="min-w-0">
        {eyebrow && (
          <div className="spoor-eyebrow">
            {EyebrowIcon && <EyebrowIcon size={14} aria-hidden="true" />}
            {eyebrow}
          </div>
        )}
        <h1 className="spoor-page-title">{title}</h1>
        {description && <p className="spoor-page-copy">{description}</p>}
      </div>
      {actions && <div className="spoor-page-actions flex min-w-0 flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Surface({
  variant = "default",
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { variant?: "default" | "muted" | "elevated" | "inverse" }) {
  return (
    <div
      className={cn(
        "spoor-surface",
        variant === "muted" && "bg-surface-muted",
        variant === "elevated" && "bg-surface-elevated shadow-[var(--spoor-shadow-elevated)]",
        variant === "inverse" && "bg-surface-inverse text-surface-inverse-foreground",
        className,
      )}
      {...props}
    />
  );
}

export function MetricCard({
  label,
  value,
  context,
  icon: Icon,
  tone = "info",
  className,
}: {
  label: React.ReactNode;
  value: React.ReactNode;
  context?: React.ReactNode;
  icon?: React.ElementType;
  tone?: PlatformTone;
  className?: string;
}) {
  return (
    <Card data-tone={tone} className={cn("spoor-metric-card overflow-hidden border-border", className)}>
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[11px] font-black uppercase tracking-[0.12em] text-muted-foreground">{label}</p>
            <p className="mt-2 text-3xl font-black tabular-nums tracking-tight text-foreground">{value}</p>
          </div>
          {Icon && <span className={cn("flex h-9 w-9 items-center justify-center rounded-lg border", toneClasses[tone])}><Icon size={17} aria-hidden="true" /></span>}
        </div>
        {context && <p className="mt-2 text-xs font-semibold leading-relaxed text-muted-foreground">{context}</p>}
      </CardContent>
    </Card>
  );
}

export function StatusBadge({ tone = "info", children, className }: { tone?: PlatformTone; children: React.ReactNode; className?: string }) {
  const Icon = toneIcons[tone];
  return (
    <Badge data-tone={tone} variant="outline" className={cn("spoor-status-badge gap-1.5 rounded-full px-2.5 py-1 text-[10px] font-black uppercase tracking-[0.08em]", toneClasses[tone], className)}>
      <Icon size={12} aria-hidden="true" />
      {children}
    </Badge>
  );
}

export function DataSourceBadge({ children, fallback = false }: { children: React.ReactNode; fallback?: boolean }) {
  return <StatusBadge tone={fallback ? "diagnostic" : "info"}>{children}</StatusBadge>;
}

export function CoverageBadge({ value, label = "Datadekking" }: { value?: number | null; label?: string }) {
  const safe = value == null || !Number.isFinite(Number(value)) ? null : Math.max(0, Math.min(100, Number(value)));
  const tone: PlatformTone = safe == null ? "stale" : safe >= 90 ? "success" : safe >= 70 ? "warning" : "danger";
  return <StatusBadge tone={tone}>{label}: {safe == null ? "onbekend" : `${Math.round(safe)}%`}</StatusBadge>;
}

export function DataQualityBadge({ label, tone = "stale" }: { label: React.ReactNode; tone?: PlatformTone }) {
  return <StatusBadge tone={tone}>{label}</StatusBadge>;
}

export function FilterBar({ children, className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("spoor-filter-bar flex min-w-0 flex-wrap items-center gap-2 rounded-xl border border-border bg-surface p-2.5", className)} {...props}>{children}</div>;
}

export const SearchField = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <label className="relative block min-w-0 flex-1">
      <span className="sr-only">{props["aria-label"] || props.placeholder || "Zoeken"}</span>
      <Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
      <Input ref={ref} type="search" className={cn("h-10 rounded-lg bg-surface-muted pl-9", className)} {...props} />
    </label>
  ),
);
SearchField.displayName = "SearchField";

export function LoadingState({ title = "Gegevens laden", description, className }: { title?: string; description?: string; className?: string }) {
  return <OperationalStatus tone="loading" icon={Loader2} title={title} description={description} className={className} />;
}

/**
 * Laadstatus voor een werkvlak (tabel, lijst, paneel): houdt de layout stabiel
 * en meldt het laden aan schermlezers. Canoniek voor `spoor-loading-workspace`.
 */
export function LoadingWorkspace({ title, description, className, descriptionClassName = "max-w-lg" }: { title: React.ReactNode; description?: React.ReactNode; className?: string; descriptionClassName?: string }) {
  return (
    <div className={cn("spoor-loading-workspace", className)} role="status" aria-live="polite">
      <div className="spoor-loading-workspace__status">
        <Loader2 className="animate-spin text-blue-500" size={18} aria-hidden="true" />
        <span>{title}</span>
      </div>
      {description && <p className={cn("relative z-[1] mt-3 text-sm font-semibold text-slate-600 dark:text-slate-300", descriptionClassName)}>{description}</p>}
    </div>
  );
}

export function ErrorState({ title, description, retry, className }: { title: string; description?: string; retry?: () => void; className?: string }) {
  return <OperationalStatus role="alert" tone="critical" title={title} description={description} actions={retry ? [{ label: tr("Opnieuw proberen"), onClick: retry }] : []} className={className} />;
}

export function SplitPane({ children, className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("spoor-split-pane grid min-h-0 min-w-0 overflow-hidden xl:grid-cols-[minmax(18rem,0.42fr)_minmax(0,1fr)]", className)} {...props}>{children}</div>;
}

export function MapPanel({ children, className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <section className={cn("spoor-map-panel relative min-h-[22rem] min-w-0 overflow-hidden bg-map-surface", className)} {...props}>{children}</section>;
}

export function ResponsiveDataList({ children, className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("spoor-responsive-data-list min-w-0 divide-y divide-border", className)} {...props}>{children}</div>;
}

export function ChartCard({ title, description, children, textAlternative, className }: { title: React.ReactNode; description?: React.ReactNode; children: React.ReactNode; textAlternative: string; className?: string }) {
  return (
    <Card className={cn("spoor-chart-card overflow-hidden", className)}>
      <CardHeader className="border-b border-border p-4">
        <CardTitle>{title}</CardTitle>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </CardHeader>
      <CardContent className="p-4">
        <div role="img" aria-label={textAlternative}>{children}</div>
      </CardContent>
    </Card>
  );
}

export function ReportSection({ title, description, actions, children, className }: { title: React.ReactNode; description?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <Surface className={cn("overflow-hidden", className)}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border p-4">
        <div><h2 className="text-lg font-black">{title}</h2>{description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}</div>
        {actions}
      </div>
      <div className="p-4">{children}</div>
    </Surface>
  );
}

export function AdminDangerZone({ title, description, actionLabel, onAction, disabled, className }: { title: string; description: string; actionLabel: string; onAction: () => void; disabled?: boolean; className?: string }) {
  return (
    <section className={cn("rounded-xl border border-danger/25 bg-danger/5 p-4", className)}>
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div><h3 className="font-black text-danger">{title}</h3><p className="mt-1 text-sm text-muted-foreground">{description}</p></div>
        <Button variant="destructive" onClick={onAction} disabled={disabled}>{actionLabel}</Button>
      </div>
    </section>
  );
}

export type { OperationalTone };
