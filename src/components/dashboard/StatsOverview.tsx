"use client";

import { AlertTriangle, Clock3, ShieldCheck, TrainFront } from "lucide-react";

import { cn } from "@/lib/utils";
import { tr } from "@/lib/phrases";

type StatsOverviewProps = {
  visibleTrainCount: number | null;
  punctualityPct: number | null;
  operationalCount: number;
  averageDelay: number | null;
  disruptionCount: number | null;
  mapPending: boolean;
  mapStale: boolean;
  alertsPending: boolean;
  alertsStale: boolean;
};

const StatsOverview = ({
  visibleTrainCount,
  punctualityPct,
  operationalCount,
  averageDelay,
  disruptionCount,
  mapPending,
  mapStale,
  alertsPending,
  alertsStale,
}: StatsOverviewProps) => {
  const missingMapLabel = mapPending ? tr("Live netwerk ophalen") : mapStale ? tr("Laatste bekende stand") : tr("Niet beschikbaar");
  const items = [
    {
      label: tr("Treinen nu"),
      value: visibleTrainCount === null ? "—" : visibleTrainCount.toLocaleString("nl-BE"),
      helper: visibleTrainCount === null || mapStale ? missingMapLabel : visibleTrainCount > 0 ? tr("Live op de kaart") : tr("Geen live posities"),
      icon: TrainFront,
      tone: mapStale ? "neutral" : "primary",
    },
    {
      label: tr("Punctualiteit"),
      value: punctualityPct === null ? "—" : `${punctualityPct}%`,
      helper: visibleTrainCount === null || mapStale ? missingMapLabel : operationalCount === 1 ? tr("1 rit gemeten") : operationalCount > 0 ? `${operationalCount} ${tr("ritten gemeten")}` : tr("Nog geen ritten gemeten"),
      icon: ShieldCheck,
      tone: punctualityPct === null ? "neutral" : punctualityPct >= 85 ? "success" : "primary",
    },
    {
      label: tr("Gem. vertraging"),
      value: averageDelay === null ? "—" : `${averageDelay} min`,
      helper: averageDelay === null ? (visibleTrainCount === null || mapStale ? missingMapLabel : tr("Nog geen ritten gemeten")) : averageDelay > 0 ? tr("Over actieve ritten") : tr("Geen vertraging gemeten"),
      icon: Clock3,
      tone: averageDelay === null ? "neutral" : averageDelay > 5 ? "warning" : "success",
    },
    {
      label: tr("Actuele storingen"),
      value: disruptionCount === null ? "—" : disruptionCount.toLocaleString("nl-BE"),
      helper: disruptionCount === null ? (alertsPending ? tr("Meldingen ophalen") : tr("Niet beschikbaar")) : alertsStale ? tr("Laatste bekende stand") : disruptionCount > 0 ? tr("Netwerkmeldingen") : tr("Geen actieve meldingen"),
      icon: AlertTriangle,
      tone: disruptionCount === null || alertsStale ? "neutral" : disruptionCount > 0 ? "warning" : "success",
    },
  ] as const;

  return (
    <section className="stitch-metric-grid stitch-user-snapshot" aria-label={tr("Netwerk in één oogopslag")} data-dashboard-summary>
      {items.map((item) => (
        <article key={item.label} className="stitch-metric-card" data-tone={item.tone}>
          <div className="stitch-metric-card__topline">
            <h2>{item.label}</h2>
            <span className={cn("stitch-metric-card__icon", `is-${item.tone}`)}>
              <item.icon size={17} aria-hidden="true" />
            </span>
          </div>
          <strong>{item.value}</strong>
          <small className="stitch-metric-caption">{item.helper}</small>
        </article>
      ))}
    </section>
  );
};

export default StatsOverview;
