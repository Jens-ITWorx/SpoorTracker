"use client";

import React, { useEffect, useRef, useState } from 'react';
import {
  LayoutDashboard,
  TrainFront,
  Map as MapIcon,
  AlertTriangle,
  Settings,
  History,
  Route as RouteIcon,
  Heart,
  User,
  Building2,
  ChevronLeft,
  ChevronRight,
  BarChart3,
  FileText,
  ShieldCheck,
  Search,
  X,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '@/api/hooks';
import { BackendStatus } from './BackendStatus';
import { useTranslation } from '@/context/LanguageContext';
import { safeGetLocalStorage, safeSetLocalStorage } from '@/lib/storage';
import { preloadRoute } from '@/lib/route-preload';
import { tr } from "@/lib/phrases";
import { ITWorxSignature } from '@/components/branding/ITWorxSignature';

const STORAGE_KEY = 'spoortrack-sidebar-collapsed';

type NavItem = {
  icon: React.ElementType;
  label: string;
  path: string;
  hash?: string;
  requiresAuth?: boolean;
  requiresAdmin?: boolean;
};

const Sidebar = () => {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const lastFocusedElement = useRef<HTMLElement | null>(null);

  const { data: authData } = useAuth();
  const user = authData?.authenticated ? authData : null;
  const isAdmin = user?.role === 'admin';
  const isAuthenticated = Boolean(user?.authenticated);
  const effectiveCollapsed = collapsed && !mobileMenuOpen;

  const navGroups: Array<{ title: string; items: NavItem[] }> = [
    {
      title: t.sidebar.core,
      items: [
        { icon: LayoutDashboard, label: t.nav.dashboard, path: '/' },
        { icon: MapIcon, label: t.nav.map, path: '/map' },
        { icon: RouteIcon, label: t.nav.planner, path: '/planner' },
        { icon: Building2, label: t.nav.stations, path: '/stations' },
        { icon: TrainFront, label: t.nav.nationalBoard, path: '/board' },
      ],
    },
    {
      title: t.sidebar.personal,
      items: [
        { icon: Heart, label: t.nav.personal, path: '/personal', requiresAuth: true },
        { icon: FileText, label: t.nav.trips, path: '/trips', requiresAuth: true },
      ],
    },
    {
      title: t.sidebar.intelligence,
      items: [
        { icon: AlertTriangle, label: t.nav.disruptions, path: '/disruptions' },
        { icon: History, label: t.nav.history, path: '/history' },
        { icon: BarChart3, label: t.nav.reports, path: '/reports', requiresAuth: true },
      ],
    },
    {
      title: t.sidebar.system,
      items: [
        { icon: ShieldCheck, label: t.nav.admin, path: '/admin', requiresAdmin: true },
        { icon: Settings, label: t.nav.settings, path: '/settings' },
      ],
    },
  ];
  const visibleNavGroups = navGroups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => (!item.requiresAuth || isAuthenticated) && (!item.requiresAdmin || isAdmin)),
    }))
    .filter((group) => group.items.length > 0);

  useEffect(() => {
    const saved = safeGetLocalStorage(STORAGE_KEY);
    if (saved === '1') setCollapsed(true);
  }, []);

  useEffect(() => {
    safeSetLocalStorage(STORAGE_KEY, collapsed ? '1' : '0');
  }, [collapsed]);

  useEffect(() => {
    const handleMobileSidebarCommand = (event: Event) => {
      const action = (event as CustomEvent<{ action?: 'open' | 'close' | 'toggle' }>).detail?.action || 'toggle';
      if (action === 'open') {
        lastFocusedElement.current = document.activeElement as HTMLElement | null;
        setMobileMenuOpen(true);
        return;
      }
      if (action === 'close') {
        setMobileMenuOpen(false);
        return;
      }
      if (!mobileMenuOpen) lastFocusedElement.current = document.activeElement as HTMLElement | null;
      setMobileMenuOpen((open) => !open);
    };
    window.addEventListener('spoortracker:toggle-mobile-sidebar', handleMobileSidebarCommand);
    return () => window.removeEventListener('spoortracker:toggle-mobile-sidebar', handleMobileSidebarCommand);
  }, [mobileMenuOpen]);

  useEffect(() => {
    window.dispatchEvent(new CustomEvent('spoortracker:mobile-sidebar-state', { detail: { open: mobileMenuOpen } }));
  }, [mobileMenuOpen]);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname, location.search, location.hash]);

  useEffect(() => {
    if (!mobileMenuOpen) return;

    const desktop = window.matchMedia('(min-width: 1024px)');
    const closeOnDesktop = () => { if (desktop.matches) setMobileMenuOpen(false); };
    desktop.addEventListener('change', closeOnDesktop);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusTimer = window.setTimeout(() => closeButtonRef.current?.focus(), 0);

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileMenuOpen(false);
        return;
      }
      if (event.key !== 'Tab') return;
      const drawer = document.querySelector<HTMLElement>('[data-mobile-sidebar-drawer="true"]');
      if (!drawer) return;
      const focusable = Array.from(drawer.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'))
        .filter((element) => element.getClientRects().length > 0 && !element.hasAttribute('disabled') && element.getAttribute('aria-hidden') !== 'true');
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      desktop.removeEventListener('change', closeOnDesktop);
      window.clearTimeout(focusTimer);
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', onKeyDown);
      lastFocusedElement.current?.focus?.();
    };
  }, [mobileMenuOpen]);

  const openUserArea = () => {
    navigate(user ? '/personal' : '/settings');
    setMobileMenuOpen(false);
  };

  const isActive = (item: NavItem) => {
    if (item.hash) return location.pathname === item.path && location.hash.toLowerCase() === item.hash.toLowerCase();
    if (item.path === '/') return location.pathname === '/';
    if (item.path === '/board') return location.pathname === '/board' || location.pathname.startsWith('/trains');
    if (item.path === '/admin') {
      return location.pathname === '/admin' && (!location.hash || location.hash === '#admin-overview');
    }
    return location.pathname === item.path || location.pathname.startsWith(`${item.path}/`);
  };

  return (
    <>
      {mobileMenuOpen && (
        <button
          type="button"
          className="fixed inset-0 z-[60] bg-black/50 backdrop-blur-[1px] lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
          aria-label="Mobiel menu sluiten"
        />
      )}

      <aside
        id="mobile-sidebar-drawer"
        data-mobile-sidebar-drawer={mobileMenuOpen ? 'true' : undefined}
        role={mobileMenuOpen ? 'dialog' : 'navigation'}
        aria-modal={mobileMenuOpen ? true : undefined}
        aria-label={mobileMenuOpen ? 'Mobiele navigatie' : 'Hoofdnavigatie'}
        aria-labelledby={mobileMenuOpen ? 'mobile-sidebar-title' : undefined}
        className={cn(
          'spoor-sidebar fixed top-14 left-0 z-[61] flex min-h-0 shrink-0 flex-col border-r border-slate-200/80 bg-[#f7fbff] text-slate-600 transition-all duration-200 dark:border-slate-800/90 dark:bg-slate-950 dark:text-slate-300 lg:relative lg:top-0 lg:bottom-auto lg:z-20 lg:h-full lg:self-stretch',
          effectiveCollapsed ? 'w-[4.25rem]' : 'w-[min(22rem,calc(100vw-1.5rem))] lg:w-64',
          mobileMenuOpen ? 'spoor-mobile-sidebar-open' : 'spoor-mobile-sidebar-closed',
        )}
      >
        <Link
          to="/"
          className={cn(
            "spoor-stitch-brand hidden shrink-0 border-b border-white/10 lg:flex",
            effectiveCollapsed ? "items-center justify-center px-2 py-5" : "flex-col px-5 py-5",
          )}
          aria-label="SpoorTracker dashboard openen"
        >
          <span className="spoor-stitch-brand__name">{effectiveCollapsed ? 'ST' : 'SpoorTracker'}</span>
          {!effectiveCollapsed && (
            <span className="spoor-stitch-brand__meta">
              <span className="spoor-stitch-brand__tagline">Railway Intelligence</span>
            </span>
          )}
        </Link>
        <div className="flex items-center justify-between gap-3 border-b border-slate-200/80 px-3 py-3 dark:border-slate-800/90 lg:hidden">
          <div className="min-w-0">
            <p id="mobile-sidebar-title" className="truncate text-base font-bold text-white">{tr("Navigatie")}</p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => { navigate('/search'); setMobileMenuOpen(false); }}
              className="spoor-mobile-tap inline-flex h-10 w-10 items-center justify-center rounded-xl bg-white text-slate-600 shadow-sm ring-1 ring-slate-200 transition-colors hover:text-blue-600 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-800"
              aria-label={tr("Zoeken")}
            >
              <Search size={17} />
            </button>
            <button
              type="button"
              ref={closeButtonRef}
              onClick={() => setMobileMenuOpen(false)}
              className="spoor-mobile-tap inline-flex h-10 w-10 items-center justify-center rounded-xl bg-white text-slate-600 shadow-sm ring-1 ring-slate-200 transition-colors hover:text-slate-950 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-800"
              aria-label="Menu sluiten"
            >
              <X size={17} />
            </button>
          </div>
        </div>

        <div className={cn("spoor-sidebar-launch shrink-0 px-2.5 pt-3 lg:hidden", effectiveCollapsed && "px-2")}>
          <Link
            to="/planner"
            onClick={() => setMobileMenuOpen(false)}
            onMouseEnter={() => preloadRoute('/planner')}
            onFocus={() => preloadRoute('/planner')}
            className={cn(
              "spoor-sidebar-launch__button group flex min-h-12 items-center rounded-2xl",
              effectiveCollapsed ? "justify-center px-2" : "gap-3 px-3.5 py-3",
            )}
            aria-label={tr("Nieuwe rit plannen")}
          >
            <span className="spoor-sidebar-launch__icon flex h-8 w-8 shrink-0 items-center justify-center rounded-xl">
              <RouteIcon size={17} />
            </span>
            {!effectiveCollapsed && (
              <>
                <span className="min-w-0 flex-1">
                  <span className="block text-[9px] font-black uppercase tracking-[0.16em]">{tr("Snel starten")}</span>
                  <span className="mt-0.5 block truncate text-sm font-black text-white">{tr("Nieuwe rit plannen")}</span>
                </span>
                <ChevronRight size={16} className="shrink-0 opacity-60 transition-transform group-hover:translate-x-0.5" />
              </>
            )}
          </Link>
        </div>

        <nav className="spoor-sidebar-nav spoor-scroll-panel flex-1 min-h-0 min-w-0 overflow-y-auto px-2 py-2 space-y-2.5">
          {visibleNavGroups.map((group) => (
            <div key={group.title} className="space-y-1">
              {!effectiveCollapsed && (
                <p className="px-3 pb-1 text-[10px] font-black uppercase tracking-[0.14em] text-slate-500 dark:text-slate-400">
                  {group.title}
                </p>
              )}
              {group.items.map((item) => {
                const isItemActive = isActive(item);
                const target = `${item.path}${item.hash || ''}`;
                return (
                  <Link
                    key={target}
                    to={target}
                    title={effectiveCollapsed ? item.label : undefined}
                    onClick={() => setMobileMenuOpen(false)}
                    onMouseEnter={() => preloadRoute(item.path)}
                    onFocus={() => preloadRoute(item.path)}
                    onTouchStart={() => preloadRoute(item.path)}
                    aria-current={isItemActive ? 'page' : undefined}
                    aria-label={`${item.label} openen`}
                    className={cn(
                      'spoor-sidebar-nav-item relative w-full flex items-center rounded-lg text-sm font-bold transition-colors group',
                      effectiveCollapsed ? 'justify-center px-2 py-2' : 'spoor-touch-action gap-2.5 px-3 py-2.5 lg:min-h-0 lg:py-2',
                      isItemActive
                        ? 'is-active bg-blue-50 text-blue-700 ring-1 ring-blue-200 shadow-sm dark:bg-blue-500/15 dark:text-blue-200 dark:ring-blue-400/20'
                        : 'text-slate-500 hover:bg-white hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/70 dark:hover:text-white',
                    )}
                  >
                    <item.icon size={18} />
                    {!effectiveCollapsed && <span className="min-w-0 flex-1 whitespace-normal break-words leading-tight">{item.label}</span>}
                    {isItemActive && (
                      <span
                        className={cn(
                          'absolute rounded-full bg-blue-400',
                          effectiveCollapsed ? 'right-2 top-2 h-1.5 w-1.5' : 'right-3 h-5 w-1',
                        )}
                      />
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="shrink-0 border-t border-slate-200/80 p-2.5 dark:border-slate-800/90">
          <button
            type="button"
            className={cn(
              'spoor-sidebar-user flex w-full cursor-pointer items-center gap-2.5 rounded-xl p-2 text-left transition-colors hover:bg-white dark:hover:bg-slate-800',
              effectiveCollapsed && 'justify-center',
            )}
            onClick={openUserArea}
            aria-label={user ? 'Persoonlijke zone openen' : tr('Instellingen openen')}
          >
            <div className="w-8 h-8 rounded-full bg-blue-600 flex items-center justify-center shrink-0">
              {user ? (
                <span className="text-white text-xs font-bold">
                  {(user.display_name ?? user.username ?? '').slice(0, 2).toUpperCase()}
                </span>
              ) : (
                <User size={15} className="text-slate-300" />
              )}
            </div>
            {!effectiveCollapsed && (
              <div className="flex-1 overflow-hidden">
                <p className="truncate text-sm font-medium text-slate-900 dark:text-white">
                  {user?.display_name ?? user?.username ?? t.header.guest}
                </p>
                <p className="text-xs text-slate-500 truncate capitalize">
                  {user?.role ?? t.sidebar.guestRole}
                </p>
              </div>
            )}
          </button>
        </div>

        {!effectiveCollapsed && (
          <div className="spoor-sidebar-owner shrink-0 px-5 pb-5 pt-3">
            <ITWorxSignature compact inverse />
          </div>
        )}

        <button
          type="button"
          onClick={() => setCollapsed(!collapsed)}
          aria-label={collapsed ? t.sidebar.expand : t.sidebar.collapse}
          aria-pressed={collapsed}
          className="spoor-sidebar-collapse absolute -right-3 top-1/2 z-10 hidden h-6 w-6 -translate-y-1/2 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-500 shadow-sm transition-colors hover:bg-slate-50 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white lg:flex"
        >
          {collapsed ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}
        </button>

        <BackendStatus />
      </aside>
    </>
  );
};

export default Sidebar;
