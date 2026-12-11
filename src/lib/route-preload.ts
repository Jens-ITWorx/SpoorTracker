type RouteLoader = () => Promise<unknown>;

const routeLoaders: Array<{ match: (path: string) => boolean; load: RouteLoader }> = [
  { match: (path) => path === '/', load: () => import('@/pages/Index') },
  { match: (path) => path.startsWith('/map'), load: () => import('@/pages/Map') },
  { match: (path) => path.startsWith('/planner'), load: () => import('@/pages/Planner') },
  { match: (path) => path.startsWith('/board') || path.startsWith('/trains'), load: () => import('@/pages/NationalBoard') },
  { match: (path) => path.startsWith('/stations'), load: () => import('@/pages/Stations') },
  { match: (path) => path.startsWith('/history'), load: () => import('@/pages/History') },
  { match: (path) => path.startsWith('/personal'), load: () => import('@/pages/Personal') },
  { match: (path) => path.startsWith('/trips'), load: () => import('@/pages/Trips') },
  { match: (path) => path.startsWith('/disruptions'), load: () => import('@/pages/Disruptions') },
  { match: (path) => path.startsWith('/reports'), load: () => import('@/pages/Reports') },
  { match: (path) => path.startsWith('/gtfs'), load: () => import('@/pages/GTFS') },
  { match: (path) => path.startsWith('/admin'), load: () => import('@/pages/Admin') },
  { match: (path) => path.startsWith('/settings'), load: () => import('@/pages/Settings') },
  { match: (path) => path.startsWith('/search'), load: () => import('@/pages/Search') },
];

const loaded = new Set<string>();

function shouldAvoidSpeculativePreload(): boolean {
  if (typeof navigator === 'undefined') return false;
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string } }).connection;
  return Boolean(connection?.saveData || /2g/.test(connection?.effectiveType || ''));
}

export function preloadRoute(path?: string | null): void {
  if (typeof window === 'undefined' || !path || shouldAvoidSpeculativePreload()) return;
  if (document.visibilityState === 'hidden') return;
  if (/^(https?:)?\/\//i.test(path) || path.startsWith('#') || path.startsWith('mailto:') || path.startsWith('tel:')) return;
  const normalized = (path.startsWith('/') ? path : `/${path}`).split('#')[0].split('?')[0] || '/';
  const loaderIndex = routeLoaders.findIndex((item) => item.match(normalized));
  if (loaderIndex < 0) return;
  const loader = routeLoaders[loaderIndex];
  const cacheKey = normalized;
  if (loaded.has(cacheKey)) return;
  loaded.add(cacheKey);
  void loader.load().catch(() => loaded.delete(cacheKey));
}

export function preloadRoutes(paths: string[]): void {
  paths.forEach(preloadRoute);
}
