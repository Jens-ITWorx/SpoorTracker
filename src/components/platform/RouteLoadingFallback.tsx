import { LoadingState, Surface } from "@/components/platform/primitives";

export function RouteLoadingFallback() {
  return (
    <div className="spoor-page">
      <div className="spoor-page-inner">
        <Surface className="overflow-hidden border-border p-4" role="status" aria-live="polite">
          <LoadingState
            title="Werkruimte laden"
            description="SpoorTracker maakt de geselecteerde werkruimte gereed."
          />
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
            {[0, 1, 2].map((item) => (
              <div key={item} className="h-24 animate-pulse rounded-lg border border-border bg-surface-muted" />
            ))}
          </div>
        </Surface>
      </div>
    </div>
  );
}
