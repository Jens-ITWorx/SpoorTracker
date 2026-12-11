"use client";

import React, { useMemo, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useTheme } from "next-themes";
import {
  Moon,
  Sun,
  User,
  LogOut,
  Settings as SettingsIcon,
  LayoutDashboard,
  Search,
  TrainFront,
  Route as RouteIcon,
  AlertCircle,
  Globe,
  X,
} from 'lucide-react';

import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { useBackendStatus, useDisturbances, useStationSearch } from '@/api/hooks';
import { useAuthContext } from '@/context/AuthContext';
import { toast } from 'sonner';
import { useTranslation } from "@/context/LanguageContext";
import { Language } from '@/lib/translations';
import { preloadRoute } from '@/lib/route-preload';
import { rememberSearch } from '@/lib/recent-searches';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import { tr } from "@/lib/phrases";
import { NotificationBell } from './NotificationBell';
import './GlobalHeader.css';

const GlobalHeader = () => {
  const { t, language, setLanguage } = useTranslation();
  const { theme, setTheme } = useTheme();
  const { user, logout } = useAuthContext();
  const { data: distData, isPending: alertsPending, isError: alertsError } = useDisturbances();
  const { offline, lastSeen } = useBackendStatus();
  const navigate = useNavigate();
  const location = useLocation();
  
  const [searchQuery, setSearchQuery] = useState('');
  const [searchFocused, setSearchFocused] = useState(false);
  const [activeSuggestion, setActiveSuggestion] = useState(-1);
  const debouncedSearchQuery = useDebouncedValue(searchQuery.trim(), 220);
  const stationSuggestionsQuery = useStationSearch(debouncedSearchQuery);
  const stationSuggestions = useMemo(() => {
    const raw = (stationSuggestionsQuery.data as UnsafeBackendPayload)?.stations || (stationSuggestionsQuery.data as UnsafeBackendPayload)?.results || (Array.isArray(stationSuggestionsQuery.data) ? stationSuggestionsQuery.data : []);
    return Array.isArray(raw) ? raw.slice(0, 5) : [];
  }, [stationSuggestionsQuery.data]);

  const suggestionsOpen = searchFocused && searchQuery.trim().length >= 2 &&
    searchQuery.trim() === debouncedSearchQuery && !stationSuggestionsQuery.isPlaceholderData && stationSuggestions.length > 0;
  const selectStation = (station: UnsafeBackendPayload) => {
    const name = String(station.name || station.standard_name || station.name_nl || station.station || station).trim().replace(/\s+/g, ' ');
    setSearchQuery(name);
    rememberSearch(name);
    setActiveSuggestion(-1);
    setSearchFocused(false);
    navigate(`/map?station=${encodeURIComponent(name)}`);
  };

  const activeAlertItems = useMemo(() => {
    const payload = distData as UnsafeBackendPayload;
    const data = payload?.data;
    const rows = Array.isArray(payload)
      ? payload
      : Array.isArray(payload?.disturbances)
        ? payload.disturbances
        : Array.isArray(payload?.results)
          ? payload.results
          : Array.isArray(payload?.items)
            ? payload.items
            : Array.isArray(data)
              ? data
              : Array.isArray(data?.disturbances)
                ? data.disturbances
                : [];
    return rows.filter((d: UnsafeBackendPayload) => {
      const status = String(d?.status || d?.state || d?.phase || '').toLowerCase();
      if (['resolved', 'closed', 'inactive', 'ended', 'cleared', 'archived'].includes(status)) return false;
      if (d?.resolved_at || d?.ended_at || d?.closed_at) return false;
      // Zelfde definitie als de storingenpagina, anders toont de badge 28
      // terwijl de pagina "0 actief" zegt (geplande werken zijn niet actief).
      if (d?.active === false || d?.is_active === false) return false;
      return true;
    });
  }, [distData]);
  const activeAlerts = activeAlertItems.length;
  const alertsUnavailable = (!distData && alertsError) || distData?.meta?.provenance?.quality === "unavailable";
  const alertsStale = !alertsUnavailable && (alertsError || distData?.meta?.provenance?.freshness === "stale");
  const alertsNote = alertsPending ? tr("Meldingen ophalen") : alertsUnavailable ? tr("Storingen niet beschikbaar") : alertsStale ? tr("Laatste bekende stand") : "";

  const handleLogout = async () => {
    try {
      await logout();
      toast.success(t.header.signOut);
      navigate('/');
    } catch (error) {
      toast.error(t.header.logoutFailed);
    }
  };

  const commitSearch = (value = searchQuery) => {
    const query = value.trim().replace(/\s+/g, ' ');
    if (!query) return;
    rememberSearch(query);
    navigate(`/search?q=${encodeURIComponent(query)}`);
    setSearchFocused(false);
  };

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    commitSearch();
  };

  const clearSearch = () => {
    setSearchQuery('');
    setSearchFocused(false);
  };

  const handleNavClick = (path: string) => {
    preloadRoute(path);
    navigate(path);
  };

  const currentSection = location.pathname === '/'
    ? t.nav.dashboard
    : location.pathname.startsWith('/planner')
      ? t.nav.planner
      : location.pathname.startsWith('/map')
        ? t.nav.map
        : location.pathname.startsWith('/board') || location.pathname.startsWith('/trains')
          ? t.nav.nationalBoard
          : location.pathname.startsWith('/stations')
            ? t.nav.stations
            : location.pathname.startsWith('/disruptions')
              ? t.nav.disruptions
              : location.pathname.startsWith('/history')
                ? t.nav.history
                : location.pathname.startsWith('/settings')
                  ? t.nav.settings
                  : tr('SpoorTracker');


  return (
    <div
      role="banner"
      className="global-header sticky top-0 z-50 w-full border-b border-slate-200/80 bg-white shadow-[0_1px_0_rgba(148,163,184,0.14)] dark:border-slate-800/90 dark:bg-slate-950"
    >
      <div className="px-2.5 sm:px-3.5 lg:px-4">
        <div className="global-header__inner flex min-w-0 items-center justify-between h-14">
          {/* Enhanced Logo Section */}
          <div className="global-header__brand flex items-center gap-2 min-w-0">
            <Link to="/" className="relative group" aria-label="SpoorTracker dashboard openen">
              <div className="absolute -inset-0.5 rounded-xl bg-gradient-to-br from-blue-600 to-sky-500 blur opacity-20 transition-opacity group-hover:opacity-35" />
              <div className="relative flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600 to-sky-500 shadow-md shadow-blue-500/15 transition-transform group-hover:scale-105 dark:shadow-blue-400/10">
                <TrainFront className="text-white" size={20} strokeWidth={2.5} />
              </div>
            </Link>
            <div className="spoor-mobile-brand-text min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="block text-lg font-bold bg-gradient-to-r from-slate-900 via-slate-800 to-slate-700 dark:from-white dark:via-slate-100 dark:to-slate-200 bg-clip-text text-transparent truncate">
                  SpoorTracker
                </span>
                <span className="spoor-header-live-dot hidden sm:block" aria-hidden="true" />
              </div>
              <div className="hidden sm:flex items-center gap-2">
                <p className="text-[10px] uppercase tracking-[0.15em] text-slate-400 dark:text-slate-500 font-semibold">
                  {currentSection}
                </p>
                {offline && (
                  <div className="w-1.5 h-1.5 rounded-full bg-rose-500 animate-pulse" title="Backend offline" />
                )}
              </div>
            </div>
          </div>

          {/* Search Bar - Desktop */}
          <form onSubmit={handleSearch} className="search hidden md:flex min-w-0 items-center flex-1 max-w-2xl mx-3 xl:mx-6">
            <div className="relative w-full">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 dark:text-slate-500" size={18} />
              <Input
                type="search"
                placeholder={t.header.searchPlaceholder}
                value={searchQuery}
                onFocus={() => setSearchFocused(true)}
                onBlur={() => { setSearchFocused(false); setActiveSuggestion(-1); }}
                onChange={(event) => {
                  setSearchQuery(event.target.value);
                  setActiveSuggestion(-1);
                  setSearchFocused(true);
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') {
                    event.preventDefault();
                    setSearchFocused(false);
                    setActiveSuggestion(-1);
                  } else if (suggestionsOpen && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
                    event.preventDefault();
                    const count = stationSuggestions.length;
                    setActiveSuggestion(index => event.key === 'ArrowDown' ? (index + 1) % count : index <= 0 ? count - 1 : index - 1);
                  } else if (event.key === 'Enter' && suggestionsOpen && stationSuggestions[activeSuggestion]) {
                    event.preventDefault();
                    selectStation(stationSuggestions[activeSuggestion]);
                  }
                }}
                role="combobox"
                aria-autocomplete="list"
                aria-label={tr("Zoeken naar station, trein of route")}
                aria-expanded={suggestionsOpen}
                aria-activedescendant={suggestionsOpen && stationSuggestions[activeSuggestion] ? `header-station-${activeSuggestion}` : undefined}
                aria-controls={suggestionsOpen ? "header-station-suggestions" : undefined}
                className="h-9 rounded-xl border-slate-200 bg-white/90 pl-9 pr-9 text-sm shadow-sm transition-all focus-visible:border-blue-300 focus-visible:ring-2 focus-visible:ring-blue-500 dark:border-slate-700 dark:bg-slate-900/90"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={clearSearch}
                  className="absolute right-2 top-1/2 inline-flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-white"
                  aria-label={tr("Zoekveld wissen")}
                >
                  <X size={14} />
                </button>
              )}
              {suggestionsOpen && (
                <div id="header-station-suggestions" role="listbox" className="absolute left-0 right-0 top-10 z-[80] overflow-hidden rounded-xl border border-slate-200/90 bg-white/98 shadow-[0_20px_48px_rgba(15,23,42,0.12)] dark:border-slate-800 dark:bg-slate-950/96 dark:shadow-[0_22px_52px_rgba(2,6,23,0.45)]">
                  <div className="bg-slate-50 px-3 py-1.5 text-[10px] font-black uppercase tracking-widest text-slate-400 dark:bg-slate-900/70 dark:text-slate-500">{t.header.stations}</div>
                  {stationSuggestions.map((s: UnsafeBackendPayload, i: number) => {
                    const name = String(s.name || s.standard_name || s.name_nl || s.station || s).trim().replace(/\s+/g, ' ');
                    return <button key={`${name || 'suggestion'}-${String(s.id || s.uri || s.standard_name || i)}`} id={`header-station-${i}`} role="option" aria-selected={i === activeSuggestion} tabIndex={-1} type="button" onMouseDown={(event) => event.preventDefault()} onClick={() => selectStation(s)} className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-blue-50 focus:bg-blue-50 aria-selected:bg-accent dark:hover:bg-blue-950/30 dark:focus:bg-blue-950/30">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-600 dark:bg-blue-950/40 dark:text-blue-300"><TrainFront size={14} /></span>
                      <span className="font-bold text-sm text-slate-800 dark:text-slate-100 truncate">{name}</span>
                    </button>;
                  })}
                </div>
              )}
            </div>
          </form>

          {/* Right Controls */}
          <div className="global-header__actions flex items-center gap-1 shrink-0 sm:gap-1.5">
            <div className="spoor-stitch-feed-status hidden items-end xl:flex">
              <span>{tr('Backend')}</span>
              <strong><i className={offline ? 'is-offline' : !lastSeen ? 'is-pending' : ''} />{offline ? tr('Niet bereikbaar') : lastSeen ? tr('Bereikbaar') : tr('Controleren…')}</strong>
            </div>
            <Button
              variant="ghost"
              size="icon"
              className="spoor-mobile-tap h-10 w-10 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 md:hidden dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
              aria-label={tr("Zoeken openen")}
              onMouseEnter={() => preloadRoute('/search')}
              onFocus={() => preloadRoute('/search')}
              onClick={() => navigate('/search')}
            >
              <Search size={18} />
            </Button>

            <Button
              type="button"
              onClick={() => handleNavClick('/planner')}
              onMouseEnter={() => preloadRoute('/planner')}
              onFocus={() => preloadRoute('/planner')}
              className="spoor-header-plan hidden h-9 items-center gap-2 rounded-xl bg-blue-600 px-3.5 text-xs font-black text-white shadow-sm hover:bg-blue-700 xl:inline-flex"
            >
              <RouteIcon size={15} />
              {tr("Plan een rit")}
            </Button>

            {/* Language Selector */}
            <div className="hidden sm:block">
              <Select value={language} onValueChange={(val: Language) => setLanguage(val)}>
                <SelectTrigger aria-label="Taal kiezen" className="h-8 w-[72px] rounded-xl border-slate-200 bg-white/85 text-xs shadow-sm dark:border-slate-700 dark:bg-slate-900/80">
                  <Globe size={14} className="mr-1" />
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="nl">NL</SelectItem>
                  <SelectItem value="en">EN</SelectItem>
                  <SelectItem value="fr">FR</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {/* Theme Toggle */}
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
              aria-label={theme === 'dark' ? 'Licht thema activeren' : 'Donker thema activeren'}
              className="spoor-mobile-tap hidden h-10 w-10 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:inline-flex sm:h-8 sm:w-8 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
            >
              {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
            </Button>

            {/* Meldingen voor favorieten (alleen ingelogd) */}
            {user && <NotificationBell />}

            {/* Real-data notification tray */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="spoor-mobile-tap relative h-10 w-10 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:h-8 sm:w-8 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
                  onMouseEnter={() => preloadRoute('/disruptions')}
                  onFocus={() => preloadRoute('/disruptions')}
                  aria-label={activeAlerts > 0 ? `${activeAlerts} actieve storingen bekijken` : tr('Storingen bekijken')}
                >
                  <AlertCircle size={18} className="text-current" />
                  {activeAlerts > 0 && (
                    <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[9px] font-bold text-white">
                      {activeAlerts > 99 ? '99+' : activeAlerts}
                    </span>
                  )}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="spoor-notification-tray w-[min(24rem,calc(100vw-1rem))] p-0">
                <DropdownMenuLabel className="flex items-center justify-between border-b border-slate-100 px-3 py-3 dark:border-slate-800">
                  <span>{tr('Netwerkmeldingen')}</span>
                  <span className="rounded-full bg-rose-500/10 px-2 py-0.5 text-[10px] font-black text-rose-600 dark:text-rose-300">{alertsPending || alertsUnavailable ? "—" : activeAlerts} {tr('actief')}</span>
                </DropdownMenuLabel>
                {alertsNote && <p role="status" className="dashboard-source-note">{alertsNote}</p>}
                {activeAlertItems.length > 0 ? activeAlertItems.slice(0, 5).map((alert: UnsafeBackendPayload, index: number) => {
                  const title = String(alert.title || alert.header || alert.cause || alert.type || tr('Netwerkmelding'));
                  const detail = String(alert.description || alert.body || alert.message || '').trim();
                  const id = String(alert.id ?? alert.uuid ?? alert.uri ?? '').trim();
                  const key = id || `${title}-${index}`;
                  return (
                    <DropdownMenuItem key={key} onClick={() => navigate(id ? `/disruptions?alert=${encodeURIComponent(id)}` : '/disruptions')} className="block cursor-pointer border-b border-slate-100 px-3 py-3 last:border-0 dark:border-slate-800">
                      <p className="line-clamp-2 text-sm font-black text-slate-900 dark:text-white">{title}</p>
                      {detail && <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-slate-500 dark:text-slate-400">{detail}</p>}
                    </DropdownMenuItem>
                  );
                }) : (
                  !alertsNote && <div className="px-4 py-6 text-center text-sm font-semibold text-slate-500">{tr('Geen actieve storingen gemeld')}</div>
                )}
                <DropdownMenuSeparator className="m-0" />
                <DropdownMenuItem onClick={() => navigate('/disruptions')} className="cursor-pointer justify-center py-3 text-xs font-black uppercase tracking-wider text-blue-600 dark:text-blue-300">
                  {tr('Volledig overzicht')}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>

            {/* User Menu */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={user ? tr('Gebruikersmenu openen') : tr('Aanmelden of instellingen openen')}
                  className="spoor-mobile-tap relative h-10 w-10 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:h-8 sm:w-8 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
                >
                  <User size={18} />
                  {user && (
                    <div className="absolute bottom-0.5 right-0.5 w-2.5 h-2.5 bg-emerald-500 rounded-full border-2 border-white dark:border-slate-900" />
                  )}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56">
                {user ? (
                  <>
                    <DropdownMenuLabel>
                      <div className="flex flex-col space-y-1">
                        <p className="text-sm font-bold">{user.display_name ?? user.username}</p>
                        <p className="text-xs text-slate-500 capitalize">{user.role}</p>
                      </div>
                    </DropdownMenuLabel>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onClick={() => handleNavClick('/')}>
                      <LayoutDashboard className="mr-2 h-4 w-4" />
                      {t.nav.dashboard}
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => handleNavClick('/settings')}>
                      <SettingsIcon className="mr-2 h-4 w-4" />
                      {t.nav.settings}
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => handleNavClick('/personal')}>
                      <User className="mr-2 h-4 w-4" />
                      {t.header.profileTrips}
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onClick={handleLogout} className="text-rose-500">
                      <LogOut className="mr-2 h-4 w-4" />
                      {t.header.signOut}
                    </DropdownMenuItem>
                  </>
                ) : (
                  <>
                    <DropdownMenuLabel>{t.header.guest}</DropdownMenuLabel>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onClick={() => navigate('/login', { state: { from: location } })}>
                      <User className="mr-2 h-4 w-4" />
                      {t.header.signIn}
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => handleNavClick('/settings')}>
                      <SettingsIcon className="mr-2 h-4 w-4" />
                      {t.nav.settings}
                    </DropdownMenuItem>
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      </div>
    </div>
  );
};

export default GlobalHeader;
