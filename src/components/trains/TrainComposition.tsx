import { Accessibility, ArrowLeft, Bike, Coffee, Plug, Ruler, Snowflake, Toilet, Users } from "lucide-react";
import { cn } from "@/lib/utils";
import { tr } from "@/lib/phrases";

type CompositionUnit = {
  material?: string;
  material_sub?: string;
  material_number?: string;
  seats_1?: number;
  seats_2?: number;
  has_bike?: boolean;
  has_toilet?: boolean;
  has_ac?: boolean;
  has_bar?: boolean;
  has_outlets?: boolean;
  has_prm?: boolean;
  length_m?: number;
};

type Composition = {
  units?: CompositionUnit[];
  unit_count?: number;
  total_seats_1?: number;
  total_seats_2?: number;
  total_length_m?: number;
};

const UNIT_AMENITIES: Array<{ key: keyof CompositionUnit; icon: typeof Snowflake; label: string }> = [
  { key: "has_ac", icon: Snowflake, label: "Airco" },
  { key: "has_outlets", icon: Plug, label: "Stopcontacten" },
  { key: "has_toilet", icon: Toilet, label: "Toilet" },
  { key: "has_bike", icon: Bike, label: "Fietsplaatsen" },
  { key: "has_prm", icon: Accessibility, label: "Rolstoeltoegankelijk" },
  { key: "has_bar", icon: Coffee, label: "Bar" },
];

function unitTitle(unit: CompositionUnit, index: number): string {
  const material = [unit.material_sub, unit.material].find((v) => v && v !== "?");
  const parts = [
    material || `${tr("Wagon")} ${index + 1}`,
    unit.material_number ? `#${unit.material_number}` : "",
    unit.seats_1 ? `${unit.seats_1}× 1e kl.` : "",
    unit.seats_2 ? `${unit.seats_2}× 2e kl.` : "",
    UNIT_AMENITIES.filter((a) => unit[a.key]).map((a) => tr(a.label)).join(", "),
  ].filter(Boolean);
  return parts.join(" · ");
}

/**
 * NMBS-app-achtige treinopstelling: horizontale wagonvisualisatie met
 * klasseaanduiding, eersteklasband en voorzieningen-iconen per rijtuig.
 * Werkt ook met alleen een wagonaantal (fallbackblokken zonder detail).
 */
export function TrainComposition({ composition, wagonFallback = 0 }: { composition?: Composition | null; wagonFallback?: number }) {
  const units = Array.isArray(composition?.units) ? (composition?.units as CompositionUnit[]) : [];
  const count = units.length || Math.min(Math.max(wagonFallback, 0), 16);
  if (!count) return null;
  const list: CompositionUnit[] = units.length ? units : Array.from({ length: count }, () => ({}));
  const detailed = units.length > 0;
  const totalSeats1 = composition?.total_seats_1 || 0;
  const totalSeats2 = composition?.total_seats_2 || 0;
  const totalLength = composition?.total_length_m || 0;

  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-black uppercase tracking-widest text-slate-400">
        <ArrowLeft size={12} aria-hidden />
        {tr("Rijrichting")}
      </div>

      <div className="overflow-x-auto pb-1">
        <div className="flex min-w-max items-start gap-[3px] px-0.5 pt-1">
          {list.map((unit, i) => {
            const isFront = i === 0;
            const isBack = i === list.length - 1 && list.length > 1;
            const cls1 = (unit.seats_1 || 0) > 0;
            const cls2 = (unit.seats_2 || 0) > 0;
            const amenities = UNIT_AMENITIES.filter((a) => unit[a.key]);
            return (
              <div key={`unit-${i}`} className="flex w-[76px] flex-col items-center" title={detailed ? unitTitle(unit, i) : `${tr("Wagon")} ${i + 1}`}>
                <div
                  className={cn(
                    "relative flex h-16 w-full flex-col items-center justify-center overflow-hidden border bg-white shadow-sm dark:bg-slate-800",
                    "border-slate-300 dark:border-slate-600",
                    isFront ? "rounded-l-[28px] rounded-r-md" : isBack ? "rounded-r-[28px] rounded-l-md" : "rounded-md",
                  )}
                >
                  {cls1 && <div className="absolute inset-x-0 top-0 h-1.5 bg-amber-400" aria-hidden />}
                  <div className="flex items-center gap-1 text-lg font-black text-blue-700 dark:text-blue-300">
                    {detailed ? (
                      cls1 && cls2 ? (
                        <>
                          <span>1</span>
                          <span className="text-[10px] font-bold text-slate-300 dark:text-slate-500">|</span>
                          <span>2</span>
                        </>
                      ) : cls1 ? (
                        <span>1</span>
                      ) : cls2 ? (
                        <span>2</span>
                      ) : (
                        <span className="text-xs font-black uppercase text-slate-400">{(unit.material || "").slice(0, 4) || "—"}</span>
                      )
                    ) : (
                      <span className="text-xs font-black text-slate-400">{i + 1}</span>
                    )}
                  </div>
                  {/* raampjesstrook */}
                  <div className="mt-1 flex items-center gap-1" aria-hidden>
                    {Array.from({ length: 4 }).map((_, w) => (
                      <span key={w} className="h-1.5 w-2.5 rounded-[2px] bg-slate-200 dark:bg-slate-600" />
                    ))}
                  </div>
                </div>
                {/* wielen */}
                <div className="-mt-[3px] flex w-full justify-between px-3" aria-hidden>
                  <span className="h-2 w-2 rounded-full border border-slate-400 bg-slate-600 dark:border-slate-500 dark:bg-slate-400" />
                  <span className="h-2 w-2 rounded-full border border-slate-400 bg-slate-600 dark:border-slate-500 dark:bg-slate-400" />
                </div>
                {detailed && (
                  <div className="mt-1 flex min-h-[14px] items-center gap-1 text-slate-500 dark:text-slate-400">
                    {amenities.slice(0, 4).map((a) => {
                      const Icon = a.icon;
                      return <Icon key={String(a.key)} size={11} aria-label={tr(a.label)} />;
                    })}
                  </div>
                )}
                <span className="mt-0.5 text-[9px] font-bold text-slate-400">{i + 1}</span>
              </div>
            );
          })}
        </div>
      </div>

      {detailed && (totalSeats1 > 0 || totalSeats2 > 0 || totalLength > 0) && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] font-bold text-slate-500 dark:text-slate-400">
          {totalSeats1 > 0 && (
            <span className="inline-flex items-center gap-1 rounded-lg bg-amber-50 px-2 py-1 text-amber-700 dark:bg-amber-900/20 dark:text-amber-300">
              <Users size={12} /> {totalSeats1} × 1e kl.
            </span>
          )}
          {totalSeats2 > 0 && (
            <span className="inline-flex items-center gap-1 rounded-lg bg-blue-50 px-2 py-1 text-blue-700 dark:bg-blue-900/20 dark:text-blue-300">
              <Users size={12} /> {totalSeats2} × 2e kl.
            </span>
          )}
          {totalLength > 0 && (
            <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2 py-1 dark:bg-slate-800">
              <Ruler size={12} /> {Math.round(totalLength)} m
            </span>
          )}
        </div>
      )}
    </div>
  );
}

export default TrainComposition;
