"use client";

import React, { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import {
  Home,
  type LucideIcon,
  Map as MapIcon,
  Route as RouteIcon,
  TrainFront,
  Menu,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { useDisturbances } from "@/api/hooks";
import { useTranslation } from "@/context/LanguageContext";
import { preloadRoute } from "@/lib/route-preload";
import { useIsMobile } from "@/hooks/use-mobile";
import { tr } from "@/lib/phrases";

type MobileNavItem = {
  label: string;
  path?: string;
  icon: LucideIcon;
  activeMatch?: (pathname: string) => boolean;
  onClick?: () => void;
  ariaLabel?: string;
  badgeCount?: number;
};

const isRouteActive = (pathname: string, path: string) => {
  if (path === "/") return pathname === "/";
  return pathname === path || pathname.startsWith(`${path}/`);
};


const isPrimaryRoute = (pathname: string) => (
  pathname === "/" ||
  pathname.startsWith("/map") ||
  pathname.startsWith("/planner") ||
  pathname.startsWith("/board") ||
  pathname.startsWith("/trains")
);

const compactBadge = (value: number) => {
  const safeValue = Number.isFinite(Number(value)) ? Math.max(0, Math.floor(Number(value))) : 0;
  return safeValue > 99 ? "99+" : String(safeValue);
};

const disturbanceRows = (payload: UnsafeBackendPayload): UnsafeBackendPayload[] => {
  const data = payload?.data;
  if (Array.isArray(payload)) return payload;
  if (Array.isArray(payload?.disturbances)) return payload.disturbances;
  if (Array.isArray(payload?.results)) return payload.results;
  if (Array.isArray(payload?.items)) return payload.items;
  if (Array.isArray(data)) return data;
  if (Array.isArray(data?.disturbances)) return data.disturbances;
  if (Array.isArray(data?.results)) return data.results;
  if (Array.isArray(data?.items)) return data.items;
  return [];
};

const countActiveDisturbances = (payload: UnsafeBackendPayload) => disturbanceRows(payload).filter((d: UnsafeBackendPayload) => {
  const status = String(d?.status || d?.state || d?.phase || '').toLowerCase();
  if (['resolved', 'closed', 'inactive', 'ended', 'cleared', 'archived'].includes(status)) return false;
  if (d?.resolved_at || d?.ended_at || d?.closed_at) return false;
  return true;
}).length;

export default function MobileBottomNav() {
  const { t } = useTranslation();
  const location = useLocation();
  const isMobile = useIsMobile();
  const { data: distData } = useDisturbances({ enabled: isMobile, live: true });
  const activeAlerts = isMobile ? countActiveDisturbances(distData) : 0;
  const [moreOpen, setMoreOpen] = useState(false);
  const secondaryLabel = location.pathname.startsWith("/reports") ? tr("Rapport") : location.pathname.startsWith("/history") ? tr("Historiek") : location.pathname.startsWith("/trips") ? tr("Ritten") : tr("Meer");

  useEffect(() => {
    const onSidebarState = (event: Event) => {
      setMoreOpen(Boolean((event as CustomEvent<{ open?: boolean }>).detail?.open));
    };
    window.addEventListener("spoortracker:mobile-sidebar-state", onSidebarState);
    return () => window.removeEventListener("spoortracker:mobile-sidebar-state", onSidebarState);
  }, []);

  const openMore = () => {
    window.dispatchEvent(new CustomEvent("spoortracker:toggle-mobile-sidebar", { detail: { action: "open" } }));
  };

  const items: MobileNavItem[] = [
    { label: "Home", path: "/", icon: Home },
    { label: tr("Kaart"), path: "/map", icon: MapIcon },
    { label: "Plan", path: "/planner", icon: RouteIcon },
    { label: tr("Bord"), path: "/board", icon: TrainFront, activeMatch: (pathname) => pathname === "/board" || pathname.startsWith("/trains") },
    {
      label: secondaryLabel,
      icon: Menu,
      badgeCount: activeAlerts,
      onClick: openMore,
      ariaLabel: t.header.openMenu,
      activeMatch: (pathname) => moreOpen || !isPrimaryRoute(pathname),
    },
  ];

  return (
    <nav
      aria-label="Mobiele hoofdnavigatie"
      className="spoor-mobile-bottom-nav fixed inset-x-0 bottom-0 z-50 max-w-[100vw] overflow-hidden border-t border-slate-200/80 bg-white/94 px-[max(0.5rem,env(safe-area-inset-left))] pb-[max(0.45rem,env(safe-area-inset-bottom))] pr-[max(0.5rem,env(safe-area-inset-right))] pt-1.5 shadow-[0_-18px_42px_rgba(15,23,42,0.10)] backdrop-blur-xl dark:border-slate-800/90 dark:bg-slate-950/94 dark:shadow-[0_-22px_46px_rgba(2,6,23,0.45)] lg:hidden"
    >
      <div className="mx-auto grid max-w-lg grid-cols-5 gap-1">
        {items.map((item) => {
          const Icon = item.icon;
          const active = item.activeMatch ? item.activeMatch(location.pathname) : item.path ? isRouteActive(location.pathname, item.path) : false;
          const content = (
            <span
              className={cn(
                "spoor-mobile-nav-item relative flex min-h-[3.15rem] flex-col items-center justify-center gap-0.5 rounded-2xl px-1 text-[10px] font-black transition-all",
                active
                  ? "bg-blue-600 text-white shadow-lg shadow-blue-500/20"
                  : "text-slate-500 hover:bg-slate-100 hover:text-slate-950 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white",
              )}
            >
              <span className="relative">
                <Icon size={20} className={cn(active && "text-white")} />
                {item.badgeCount && item.badgeCount > 0 ? (
                  <span className="absolute -right-2 -top-2 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[9px] font-black leading-none text-white ring-2 ring-white dark:ring-slate-950" aria-label={`${item.badgeCount} actieve storingen`}>
                    {compactBadge(item.badgeCount)}
                  </span>
                ) : null}
              </span>
              <span className="max-w-full truncate leading-none">{item.label}</span>
            </span>
          );

          if (item.path) {
            return (
              <Link key={item.path} to={item.path} onMouseEnter={() => preloadRoute(item.path)} onFocus={() => preloadRoute(item.path)} onTouchStart={() => preloadRoute(item.path)} aria-current={active ? "page" : undefined} aria-label={`${item.label} openen`} className="min-w-0">
                {content}
              </Link>
            );
          }

          return (
            <button
              key={item.label}
              type="button"
              onClick={item.onClick}
              className="min-w-0 text-left"
              aria-label={item.ariaLabel || item.label}
              aria-current={active ? "page" : undefined}
              aria-expanded={item.onClick ? moreOpen : undefined}
              aria-controls={item.onClick ? "mobile-sidebar-drawer" : undefined}
              aria-pressed={item.onClick ? active : undefined}
              onMouseEnter={() => item.path ? preloadRoute(item.path) : undefined}
              onFocus={() => item.path ? preloadRoute(item.path) : undefined}
            >
              {content}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
