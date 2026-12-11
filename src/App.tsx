import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import React, { Suspense, useEffect, useState } from "react";
import { ThemeProvider } from "next-themes";
import { LanguageProvider } from "./context/LanguageContext";
import { AuthProvider, useAuthContext } from "./context/AuthContext";
import ProtectedRoute from "./components/auth/ProtectedRoute";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { toast } from "sonner";
import { ApiRequestError } from "./api/fetch";
import { preloadRoutes } from "./lib/route-preload";
import { lazyRoute } from "./lib/lazy-route";
import { tr } from "@/lib/phrases";
import "./styles/next-level.css";
import { AppShell } from "./components/platform/AppShell";
import { RouteLoadingFallback } from "./components/platform/RouteLoadingFallback";
import { RouteNotFound } from "./components/platform/RouteNotFound";
import Login, { safeLoginRedirect } from "./pages/Login";
import { GUEST_MODE_EVENT, GUEST_MODE_KEY } from "./lib/auth-storage";
import { Loader2, TrainFront } from "lucide-react";

let likelyRoutesPreloaded = false;
const serviceWorkerUpdateToastsShown = new Set<string>();

const readGuestMode = () => typeof window !== 'undefined' && window.sessionStorage.getItem(GUEST_MODE_KEY) === '1';

const useGuestMode = () => {
  const [guestMode, setGuestMode] = useState(readGuestMode);

  useEffect(() => {
    const syncGuestMode = () => setGuestMode(readGuestMode());
    window.addEventListener(GUEST_MODE_EVENT, syncGuestMode);
    return () => window.removeEventListener(GUEST_MODE_EVENT, syncGuestMode);
  }, []);

  const activateGuestMode = () => {
    window.sessionStorage.setItem(GUEST_MODE_KEY, '1');
    window.dispatchEvent(new Event(GUEST_MODE_EVENT));
  };

  return { guestMode, activateGuestMode };
};

const Index = lazyRoute(() => import("./pages/Index"));
const Disruptions = lazyRoute(() => import("./pages/Disruptions"));
const NationalBoard = lazyRoute(() => import("./pages/NationalBoard"));
const Stations = lazyRoute(() => import("./pages/Stations"));
const LiveNetworkMap = lazyRoute(() => import("./pages/Map"));
const History = lazyRoute(() => import("./pages/History"));
const Settings = lazyRoute(() => import("./pages/Settings"));
const Planner = lazyRoute(() => import("./pages/Planner"));
const Personal = lazyRoute(() => import("./pages/Personal"));
const Reports = lazyRoute(() => import("./pages/Reports"));
const Admin = lazyRoute(() => import("./pages/Admin"));
const GTFS = lazyRoute(() => import("./pages/GTFS"));
const Trips = lazyRoute(() => import("./pages/Trips"));
const TrainDetail = lazyRoute(() => import("./pages/TrainDetail"));
const SearchPage = lazyRoute(() => import("./pages/Search"));

const TrainRedirect = () => {
  const location = useLocation();
  return <Navigate to={`/board${location.search || ''}`} replace />;
};

const ScrollRestoration = () => {
  const { pathname, hash } = useLocation();

  useEffect(() => {
    if (hash) {
      const target = document.getElementById(hash.slice(1));
      if (target) {
        target.scrollIntoView({ block: 'start', behavior: 'auto' });
        return;
      }
    }
    const main = document.getElementById('main-content');
    if (main) {
      main.scrollTo({ top: 0, left: 0, behavior: 'auto' });
      main.focus({ preventScroll: true });
    } else {
      window.scrollTo({ top: 0, left: 0, behavior: 'auto' });
    }
  }, [pathname, hash]);

  return null;
};



function requestIdle(callback: () => void) {
  if (typeof window === 'undefined') return;
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string } }).connection;
  if (connection?.saveData || /2g/.test(connection?.effectiveType || '')) return;
  const idle = (window as typeof window & { requestIdleCallback?: (cb: () => void, opts?: { timeout?: number }) => number }).requestIdleCallback;
  if (idle) {
    idle(callback, { timeout: 2500 });
    return;
  }
  window.setTimeout(callback, 1200);
}

const PreloadLikelyRoutes = () => {
  useEffect(() => {
    if (likelyRoutesPreloaded) return;
    likelyRoutesPreloaded = true;
    requestIdle(() => {
      const isMobile = window.matchMedia?.('(max-width: 767px)').matches ?? false;
      preloadRoutes(isMobile ? ['/board', '/planner', '/search'] : ['/map', '/board', '/planner', '/search']);
    });
  }, []);

  return null;
};


const ServiceWorkerUpdateNotice = () => {
  useEffect(() => {
    const onUpdate = (event: Event) => {
      const detail = (event as CustomEvent<{ cache?: string; previousCaches?: string[] }>).detail || {};
      const cache = detail.cache || 'unknown';
      if (serviceWorkerUpdateToastsShown.has(cache)) return;
      serviceWorkerUpdateToastsShown.add(cache);
      toast.info('SpoorTracker is bijgewerkt', {
        description: cache !== 'unknown'
          ? `Nieuwe cache actief (${cache}${detail.previousCaches?.length ? `, vervangt ${detail.previousCaches.length} oudere cache(s)` : ''}). Herlaad wanneer je de nieuwste versie meteen wilt gebruiken.`
          : 'Herlaad de pagina wanneer je de nieuwste versie meteen wilt gebruiken.',
        action: {
          label: 'Herlaad',
          onClick: () => window.location.reload(),
        },
      });
    };
    window.addEventListener('spoortracker:service-worker-updated', onUpdate);
    return () => window.removeEventListener('spoortracker:service-worker-updated', onUpdate);
  }, []);
  return null;
};


const NOT_FOUND_META = { title: 'Pagina niet gevonden', description: 'De gevraagde pagina bestaat niet in SpoorTracker.' };

const ROUTE_TITLES: Array<{ match: RegExp; title: string; description: string }> = [
  { match: /^\/$/, title: 'Dashboard', description: 'Realtime overzicht van treinen, vertragingen en netwerkstatus.' },
  { match: /^\/map/, title: 'Live kaart', description: 'Live treinen op de kaart met lagen, filters en details.' },
  { match: /^\/planner/, title: 'Routeplanner', description: 'Plan een treinreis en vergelijk verbindingen.' },
  { match: /^(\/board|\/trains)/, title: 'Vertrekbord', description: 'Nationaal vertrekbord en treindetails.' },
  { match: /^\/stations/, title: 'Stations', description: 'Zoek stations en bekijk faciliteiten, perrons en vertrekken.' },
  { match: /^\/history/, title: 'Historiek', description: 'Historische treinritten, vertragingen en export.' },
  { match: /^\/personal/, title: 'Persoonlijk', description: 'Favorieten, routines en persoonlijke reiscontext.' },
  { match: /^\/trips/, title: 'Mijn ritten', description: 'Beheer en exporteer je persoonlijke ritten.' },
  { match: /^\/disruptions/, title: 'Storingen', description: 'Actuele en historische netwerkstoringen.' },
  { match: /^\/reports/, title: 'Rapporten', description: 'Analyseer vertragingen, routes en netwerkprestaties.' },
  { match: /^\/gtfs/, title: 'GTFS', description: 'Dienstregelingsdata, importstatus en planning.' },
  { match: /^\/admin/, title: 'Admin', description: 'Systeemstatus, logs en onderhoud.' },
  { match: /^\/settings/, title: 'Instellingen', description: 'Configuratie, thema en runtime-instellingen.' },
  { match: /^\/search/, title: 'Zoeken', description: 'Zoek stations, treinen en routes.' },
];

const conciseRouteValue = (value?: string | null) => {
  const normalized = String(value || '').trim().replace(/\s+/g, ' ');
  return normalized.length > 64 ? `${normalized.slice(0, 61)}…` : normalized;
};

const setMetaContent = (selector: string, content: string) => {
  let node = document.querySelector<HTMLMetaElement>(selector);
  if (!node) {
    node = document.createElement('meta');
    const name = selector.match(/name="([^"]+)"/)?.[1];
    if (name) node.setAttribute('name', name);
    document.head.appendChild(node);
  }
  node.content = content;
};

const routeLabel = (pathname: string, search = '') => {
  const meta = ROUTE_TITLES.find((item) => item.match.test(pathname)) || NOT_FOUND_META;
  const params = new URLSearchParams(search);
  const q = conciseRouteValue(params.get('q'));
  const train = conciseRouteValue(params.get('train'));
  const station = conciseRouteValue(params.get('station'));
  const suffix = q ? `: ${q}` : train ? `: ${tr('trein')} ${train}` : station ? `: ${station}` : '';
  // Basistitel eerst vertalen; de suffix bevat dynamische waarden (query,
  // treinnummer) die geen woordenboeksleutel zijn.
  return { ...meta, title: `${tr(meta.title)}${suffix}` };
};

const RouteMetadata = () => {
  const { pathname, search } = useLocation();
  const { user, loading } = useAuthContext();
  const { guestMode } = useGuestMode();
  const routeMeta = React.useMemo(() => routeLabel(pathname, search), [pathname, search]);

  useEffect(() => {
    const isLoginLanding = !loading && !user && (pathname === '/login' || (pathname === '/' && !guestMode));
    const meta = isLoginLanding
      ? { title: 'Welkom terug', description: 'Meld je aan bij SpoorTracker of ga verder in gastmodus.' }
      : routeMeta;
    document.title = `${tr(meta.title)} · SpoorTracker`;
    setMetaContent('meta[name="description"]', tr(meta.description));
  }, [guestMode, loading, pathname, routeMeta, user]);

  return null;
};

const RouteLiveAnnouncer = () => {
  const { pathname, search } = useLocation();
  const { user, loading } = useAuthContext();
  const { guestMode } = useGuestMode();
  const [label, setLabel] = React.useState('');
  const routeMeta = React.useMemo(() => routeLabel(pathname, search), [pathname, search]);

  useEffect(() => {
    const isLoginLanding = !loading && !user && (pathname === '/login' || (pathname === '/' && !guestMode));
    const meta = isLoginLanding ? { title: 'Welkom terug' } : routeMeta;
    setLabel(`${tr(meta.title)} ${tr('geopend')}`);
  }, [guestMode, loading, pathname, routeMeta, user]);

  return <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">{label}</div>;
};

const RouteErrorBoundary = ({ children }: { children: React.ReactNode }) => {
  const location = useLocation();
  return <ErrorBoundary key={location.pathname} resetKey={location.search}>{children}</ErrorBoundary>;
};

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) => {
        if (error instanceof ApiRequestError) {
          if (error.isCancelled) return false;
          if ([400, 401, 403, 404].includes(error.status || 0)) return false;
        }
        return failureCount < 1;
      },
      retryDelay: (attempt, error) => {
        if (error instanceof ApiRequestError && error.retryAfterSeconds !== undefined) {
          return Math.min(10_000, Math.max(0, error.retryAfterSeconds * 1000));
        }
        return Math.min(5_000, 500 * Math.pow(2, attempt));
      },
      staleTime: 10_000,
      gcTime: 5 * 60_000,
      refetchOnWindowFocus: false,
      refetchOnReconnect: true,
      refetchIntervalInBackground: false,
    },
  },
});

const ApplicationViewport = () => {
  const { user, loading } = useAuthContext();
  const location = useLocation();
  const { guestMode, activateGuestMode } = useGuestMode();

  const isLoginRoute = location.pathname === '/login';
  const isGuestLanding = location.pathname === '/';

  if (!loading && !user && (isLoginRoute || (isGuestLanding && !guestMode))) {
    return <Login onGuest={activateGuestMode} />;
  }

  if (!loading && user && isLoginRoute) {
    return <Navigate to={safeLoginRedirect(location.state?.from)} replace />;
  }

  if (loading && (isLoginRoute || (isGuestLanding && !guestMode))) {
    return (
      <div className="stitch-login-loading" role="status" aria-label="Sessie controleren">
        <TrainFront aria-hidden="true" />
        <Loader2 className="animate-spin" aria-hidden="true" />
      </div>
    );
  }

  return (
    <AppShell>
      <RouteErrorBoundary>
        <Suspense fallback={<RouteLoadingFallback />}>
          <Routes>
            <Route path="/" element={<Index />} />
            <Route path="/login" element={<Navigate to="/" replace />} />
            <Route path="/planner" element={<Planner />} />
            <Route path="/disruptions" element={<Disruptions />} />
            <Route path="/board" element={<NationalBoard />} />
            <Route path="/trains" element={<TrainRedirect />} />
            <Route path="/trains/:trainId" element={<TrainDetail />} />
            <Route path="/stations" element={<Stations />} />
            <Route path="/map" element={<LiveNetworkMap />} />
            <Route path="/history" element={<History />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/personal" element={<ProtectedRoute><Personal /></ProtectedRoute>} />
            <Route path="/reports" element={<ProtectedRoute><Reports /></ProtectedRoute>} />
            <Route path="/admin" element={<ProtectedRoute adminOnly><Admin /></ProtectedRoute>} />
            <Route path="/gtfs" element={<ProtectedRoute adminOnly><GTFS /></ProtectedRoute>} />
            <Route path="/trips" element={<ProtectedRoute><Trips /></ProtectedRoute>} />
            <Route path="/search" element={<SearchPage />} />
            <Route path="*" element={<RouteNotFound />} />
          </Routes>
        </Suspense>
      </RouteErrorBoundary>
    </AppShell>
  );
};

const App = () => (
  <QueryClientProvider client={queryClient}>
    <ThemeProvider attribute="class" defaultTheme="light" enableSystem>
      <LanguageProvider>
        <AuthProvider>
          <TooltipProvider>
            <BrowserRouter>
              <ScrollRestoration />
              <RouteMetadata />
              <RouteLiveAnnouncer />
              <PreloadLikelyRoutes />
              <ServiceWorkerUpdateNotice />
              <ApplicationViewport />
              <Sonner />
            </BrowserRouter>
          </TooltipProvider>
        </AuthProvider>
      </LanguageProvider>
    </ThemeProvider>
  </QueryClientProvider>
);

export default App;
