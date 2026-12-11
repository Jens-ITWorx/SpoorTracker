import { ArrowRight, LayoutDashboard, MapPinOff } from "lucide-react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { StatusBadge, Surface } from "@/components/platform/primitives";

export function RouteNotFound() {
  return (
    <div className="spoor-page">
      <div className="spoor-page-inner flex min-h-[min(42rem,calc(100dvh-7rem))] items-center justify-center">
        <Surface className="w-full max-w-3xl overflow-hidden border-border">
          <div className="grid gap-0 md:grid-cols-[minmax(0,1fr)_15rem]">
            <div className="p-6 sm:p-8">
              <StatusBadge tone="diagnostic">Route 404</StatusBadge>
              <h1 className="mt-5 text-3xl font-black tracking-tight text-foreground sm:text-4xl">
                Deze pagina bestaat niet
              </h1>
              <p className="mt-3 max-w-xl text-sm font-semibold leading-6 text-muted-foreground">
                De route die je probeerde te openen is niet beschikbaar. Ga terug naar het operationele dashboard of open meteen het nationale vertrekbord.
              </p>
              <div className="mt-6 flex flex-col gap-2 sm:flex-row">
                <Button asChild>
                  <Link to="/">
                    <LayoutDashboard aria-hidden="true" />
                    Dashboard openen
                  </Link>
                </Button>
                <Button asChild variant="outline">
                  <Link to="/board">
                    Vertrekbord openen
                    <ArrowRight aria-hidden="true" />
                  </Link>
                </Button>
              </div>
            </div>
            <div className="relative hidden min-h-72 overflow-hidden border-l border-border bg-surface-inverse text-surface-inverse-foreground md:flex md:items-center md:justify-center">
              <div className="absolute inset-0 opacity-30 [background-image:radial-gradient(circle_at_2px_2px,currentColor_1px,transparent_0)] [background-size:20px_20px]" />
              <div className="relative flex flex-col items-center gap-4 text-center">
                <span className="flex h-20 w-20 items-center justify-center rounded-2xl border border-white/15 bg-white/10">
                  <MapPinOff size={38} aria-hidden="true" />
                </span>
                <span className="text-xs font-black uppercase tracking-[0.18em] opacity-70">Spoor niet gevonden</span>
              </div>
            </div>
          </div>
        </Surface>
      </div>
    </div>
  );
}
