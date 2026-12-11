import { useEffect, useMemo, useSyncExternalStore } from "react";
import { API_BASE, apiFetch } from "@/api/fetch";

type RealtimeOptions = {
  url?: string;
  pollUrl?: string;
  intervalMs?: number;
  enabled?: boolean;
  /** REST-poll als de WebSocket wegvalt. Uit voor consumers die de feed zelf pollen. */
  pollFallback?: boolean;
};

type RealtimeState<T = UnsafeBackendPayload> = {
  data: T | null;
  connected: boolean;
  status: "idle" | "connecting" | "open" | "polling" | "stale" | "offline" | "closed" | "error";
  lastUpdate: number | null;
  error: string | null;
};

type Listener = () => void;

const DEFAULT_WS_URL = "/ws/live-trains";
const DEFAULT_POLL_URL = "/api/map/live?limit=1000";
const DEFAULT_INTERVAL = 15000;

let state: RealtimeState = {
  data: null,
  connected: false,
  status: "idle",
  lastUpdate: null,
  error: null,
};

const listeners = new Set<Listener>();

let ws: WebSocket | null = null;
let pollTimer: ReturnType<typeof setInterval> | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let heartbeatTimer: ReturnType<typeof setInterval> | null = null;
let refCount = 0;
let reconnectAttempt = 0;
let activeUrl = DEFAULT_WS_URL;
let activePollUrl = DEFAULT_POLL_URL;
let activePollFallback = true;
let activeIntervalMs = DEFAULT_INTERVAL;
let manualStop = false;
let lastConnectAttemptAt = 0;
let activeConfigKey = "";
let pollInFlight = false;
let pollAbortController: AbortController | null = null;
let browserListenersAttached = false;

function emit() {
  listeners.forEach((listener) => listener());
}

function setState(patch: Partial<RealtimeState>) {
  state = { ...state, ...patch };
  emit();
}

function snapshot() {
  return state;
}

function subscribe(listener: Listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function deriveWsUrl() {
  const explicit = import.meta.env.VITE_WS_URL;
  if (explicit) return explicit;
  if (API_BASE && /^https?:\/\//i.test(API_BASE)) {
    const apiUrl = new URL(API_BASE);
    apiUrl.protocol = apiUrl.protocol === "https:" ? "wss:" : "ws:";
    apiUrl.pathname = DEFAULT_WS_URL;
    apiUrl.search = "";
    apiUrl.hash = "";
    return apiUrl.toString();
  }
  return DEFAULT_WS_URL;
}

function normalizeWsUrl(path: string) {
  if (/^wss?:\/\//i.test(path)) return path;
  if (API_BASE && /^https?:\/\//i.test(API_BASE)) {
    const apiUrl = new URL(API_BASE);
    apiUrl.protocol = apiUrl.protocol === "https:" ? "wss:" : "ws:";
    apiUrl.pathname = path.startsWith("/") ? path : `/${path}`;
    apiUrl.search = "";
    apiUrl.hash = "";
    return apiUrl.toString();
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path.startsWith("/") ? path : `/${path}`}`;
}

function clearReconnect() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

function clearHeartbeat() {
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer);
    heartbeatTimer = null;
  }
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  if (pollAbortController) {
    pollAbortController.abort();
    pollAbortController = null;
  }
  pollInFlight = false;
}

async function pollOnce() {
  if (pollInFlight || manualStop || refCount <= 0 || !activePollFallback) return;
  // setInterval loopt door in een verborgen tab; daar heeft niemand de data nodig.
  // Bij terugkeer pollt handleVisibilityChange meteen.
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  pollInFlight = true;
  const controller = new AbortController();
  pollAbortController = controller;
  try {
    const json = await apiFetch<UnsafeBackendPayload>(activePollUrl, {
      cache: "no-store",
      signal: controller.signal,
      timeoutMs: Math.max(5_000, Math.min(activeIntervalMs - 500, 12_000)),
    });
    setState({
      data: json || null,
      connected: false,
      status: "polling",
      lastUpdate: Date.now(),
      error: null,
    });
  } catch (err) {
    if (controller.signal.aborted) return;
    setState({
      connected: false,
      status: state.data ? "stale" : "offline",
      error: err instanceof Error ? err.message : "Polling failed",
    });
  } finally {
    if (pollAbortController === controller) pollAbortController = null;
    pollInFlight = false;
  }
}

function startPolling() {
  if (pollTimer || !activePollFallback) return;
  void pollOnce();
  pollTimer = setInterval(pollOnce, activeIntervalMs);
}

function closeSocket() {
  clearHeartbeat();
  if (!ws) return;
  const closing = ws;
  ws = null;
  closing.onopen = null;
  closing.onmessage = null;
  closing.onclose = null;
  closing.onerror = null;
  try {
    closing.close();
  } catch {
    // ignore close errors
  }
}

function scheduleReconnect() {
  if (manualStop || reconnectTimer || refCount <= 0) return;
  const baseWait = Math.min(45_000, 2_500 * Math.pow(1.8, reconnectAttempt++));
  const jitter = Math.floor(Math.random() * 750);
  const wait = baseWait + jitter;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectSocket();
  }, wait);
}

function connectSocket() {
  if (typeof window === "undefined" || manualStop || refCount <= 0) return;
  if (!window.navigator.onLine) {
    setState({ connected: false, status: state.data ? "stale" : "offline", error: "Browser is offline" });
    stopPolling();
    startPolling();
    scheduleReconnect();
    return;
  }
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  const now = Date.now();
  if (now - lastConnectAttemptAt < 2000) return;
  lastConnectAttemptAt = now;

  clearReconnect();
  closeSocket();
  setState({ status: "connecting", error: null });

  try {
    const socket = new WebSocket(normalizeWsUrl(activeUrl));
    ws = socket;

    socket.onopen = () => {
      if (ws !== socket) return;
      reconnectAttempt = 0;
      stopPolling();
      setState({ connected: true, status: "open", lastUpdate: Date.now(), error: null });

      clearHeartbeat();
      heartbeatTimer = setInterval(() => {
        if (ws !== socket || socket.readyState !== WebSocket.OPEN) return;
        try {
          socket.send(JSON.stringify({ type: "ping", ts: Date.now() }));
        } catch {
          // the close handler will recover
        }
        const ageMs = state.lastUpdate ? Date.now() - state.lastUpdate : Number.POSITIVE_INFINITY;
        if (ageMs > 60_000) {
          setState({ connected: false, status: state.data ? "stale" : "polling", error: "Realtime socket is stil; polling fallback actief" });
          startPolling();
        }
      }, 25000);
    };

    socket.onmessage = (evt) => {
      if (ws !== socket) return;
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === "heartbeat") {
          setState({ connected: true, status: "open", lastUpdate: Date.now(), error: null });
          return;
        }
        const actualData = msg.data || (msg.type === "FeatureCollection" ? msg : msg.payload || msg);

        // Ignore empty websocket snapshots so polling reconciliation remains authoritative.
        if (
          actualData == null ||
          (Array.isArray(actualData) && actualData.length === 0)
        ) {
          return;
        }

        setState({
          data: actualData,
          connected: true,
          status: "open",
          lastUpdate: Date.now(),
          error: null,
        });
      } catch {
        // Ignore malformed realtime messages; keep the last good snapshot.
      }
    };

    socket.onclose = () => {
      if (ws === socket) ws = null;
      clearHeartbeat();
      setState({ connected: false, status: "closed" });
      startPolling();
      if (document.visibilityState !== "hidden") scheduleReconnect();
    };

    socket.onerror = () => {
      setState({ connected: false, status: "error", error: "WebSocket connection failed" });
      try {
        socket.close();
      } catch {
        // ignore close errors
      }
    };
  } catch (err) {
    setState({ connected: false, status: "error", error: err instanceof Error ? err.message : "WebSocket unavailable" });
    startPolling();
    scheduleReconnect();
  }
}

function configure(options: RealtimeOptions): boolean {
  const nextUrl = options.url || deriveWsUrl();
  const nextPollUrl = options.pollUrl || DEFAULT_POLL_URL;
  const nextIntervalMs = options.intervalMs || DEFAULT_INTERVAL;
  const nextPollFallback = options.pollFallback ?? true;
  const nextKey = JSON.stringify({ url: nextUrl, pollUrl: nextPollUrl, intervalMs: nextIntervalMs, pollFallback: nextPollFallback });
  const changed = activeConfigKey !== "" && activeConfigKey !== nextKey;
  activeUrl = nextUrl;
  activePollUrl = nextPollUrl;
  activeIntervalMs = nextIntervalMs;
  activePollFallback = nextPollFallback;
  activeConfigKey = nextKey;
  return changed;
}

function restartTransportsForConfigChange() {
  clearReconnect();
  closeSocket();
  stopPolling();
  reconnectAttempt = 0;
  lastConnectAttemptAt = 0;
  setState({ connected: false, status: "connecting", error: null });
}

function handleVisibilityChange() {
  if (manualStop || refCount <= 0) return;
  if (document.visibilityState === "visible") {
    void pollOnce();
    if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) connectSocket();
  }
}

function handleBrowserOnline() {
  if (manualStop || refCount <= 0) return;
  reconnectAttempt = 0;
  void pollOnce();
  connectSocket();
}

function handleBrowserOffline() {
  if (manualStop || refCount <= 0) return;
  setState({ connected: false, status: state.data ? "stale" : "offline", error: "Browser is offline" });
  startPolling();
}

function attachBrowserListeners() {
  if (browserListenersAttached || typeof window === "undefined") return;
  document.addEventListener("visibilitychange", handleVisibilityChange);
  window.addEventListener("online", handleBrowserOnline);
  window.addEventListener("offline", handleBrowserOffline);
  browserListenersAttached = true;
}

function detachBrowserListeners() {
  if (!browserListenersAttached || typeof window === "undefined") return;
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  window.removeEventListener("online", handleBrowserOnline);
  window.removeEventListener("offline", handleBrowserOffline);
  browserListenersAttached = false;
}

function startSharedRealtime(options: RealtimeOptions) {
  const changed = configure(options);
  refCount += 1;
  manualStop = false;
  attachBrowserListeners();
  if (changed) restartTransportsForConfigChange();
  connectSocket();

  return () => {
    refCount = Math.max(0, refCount - 1);
    if (refCount > 0) return;
    manualStop = true;
    detachBrowserListeners();
    clearReconnect();
    closeSocket();
    stopPolling();
    setState({ connected: false, status: "closed" });
    activeConfigKey = "";
  };
}

export function useRealtime<T = UnsafeBackendPayload>(options: RealtimeOptions = {}) {
  const storeState = useSyncExternalStore(subscribe, snapshot, snapshot) as RealtimeState<T>;
  const enabled = options.enabled ?? true;
  const url = options.url;
  const pollUrl = options.pollUrl;
  const intervalMs = options.intervalMs;
  const pollFallback = options.pollFallback;

  useEffect(() => {
    if (!enabled) return;
    return startSharedRealtime({ url, pollUrl, intervalMs, enabled, pollFallback });
  }, [enabled, url, pollUrl, intervalMs, pollFallback]);

  return {
    data: storeState.data,
    connected: storeState.connected,
    status: storeState.status,
    lastUpdate: storeState.lastUpdate,
    error: storeState.error,
  };
}

export function useRealtimeTrains(options: { enabled?: boolean; pollFallback?: boolean } = {}) {
  const { data, connected, status, lastUpdate, error } = useRealtime<UnsafeBackendPayload>({
    enabled: options.enabled,
    pollFallback: options.pollFallback,
  });

  const trains = useMemo(() => {
    const payload = data as UnsafeBackendPayload;
    if (!payload) return [];

    let raw: UnsafeBackendPayload[] = [];

    if (payload.type === "FeatureCollection" && Array.isArray(payload.features)) {
      raw = payload.features
        .filter((f: UnsafeBackendPayload) => f?.geometry?.type === "Point" && Array.isArray(f.geometry.coordinates))
        .map((f: UnsafeBackendPayload) => {
          const [lon, lat] = f.geometry.coordinates;
          const p = f.properties || {};
          return {
            id: p.id || p.train_no,
            trainNum: p.train_no || p.id,
            type: p.category,
            from: p.origin,
            to: p.destination,
            origin: p.origin,
            destination: p.destination,
            direction: p.destination,
            delay: p.delay_sec ?? (p.delay_min ?? 0) * 60,
            delay_seconds: p.delay_sec ?? (p.delay_min ?? 0) * 60,
            platform: p.platform,
            status: p.status,
            lat,
            lon,
            active: true,
            previous_stop: p.previous_station,
            next_stop: p.next_station,
            bearing: p.bearing,
            is_estimated: p.is_estimated,
          };
        });
    } else {
      raw = Array.isArray(payload)
        ? payload
        : Array.isArray(payload.trains)
          ? payload.trains
          : Array.isArray(payload.vehicles)
            ? payload.vehicles
            : Array.isArray(payload.data)
              ? payload.data
              : [];
    }

    return raw.filter((t: UnsafeBackendPayload) => {
      const lat = t?.lat ?? t?.latitude;
      const lon = t?.lon ?? t?.longitude;
      const latNum = Number(lat);
      const lonNum = Number(lon);
      return Number.isFinite(latNum)
        && Number.isFinite(lonNum)
        && !(latNum === 0 && lonNum === 0)
        && latNum >= 49.0
        && latNum <= 52.3
        && lonNum >= 2.0
        && lonNum <= 6.8;
    });
  }, [data]);

  return {
    trains,
    status: connected ? "open" : status,
    connected,
    lastUpdate,
    error,
  } as const;
}
