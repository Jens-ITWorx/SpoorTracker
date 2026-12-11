/**
 * Core API fetch wrapper with timeout, retry, and centralized error handling.
 *
 * `apiFetch()` intentionally preserves the historical SpoorTracker behaviour:
 * backend envelopes shaped as `{ meta, data, error }` are unwrapped and return
 * `data`. Newer code that needs provenance/metadata should use
 * `apiFetchRaw()` or `apiFetchEnvelope()` explicitly.
 */

export const API_BASE = (() => {
  const base = String(import.meta.env.VITE_API_BASE || '').trim();
  return base.replace(/\/+$/, '');
})();

export function buildApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  if (!API_BASE) return path;
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
}

export type ApiFetchOptions = Omit<RequestInit, 'body'> & {
  body?: unknown;
  timeoutMs?: number;
  maxAttempts?: number;
};

export type ApiEnvelope<T = unknown, M extends Record<string, unknown> = Record<string, unknown>> = {
  meta: M;
  data: T;
  error: unknown | null;
};

export class ApiRequestError extends Error {
  cause?: unknown;
  status?: number;
  url: string;
  isNetworkError: boolean;
  isTimeout: boolean;
  isCancelled: boolean;
  retryAfterSeconds?: number;

  constructor(message: string, options: { url: string; status?: number; cause?: unknown; isTimeout?: boolean; isCancelled?: boolean; retryAfterSeconds?: number }) {
    super(message);
    this.name = 'ApiRequestError';
    this.url = options.url;
    this.status = options.status;
    this.cause = options.cause;
    this.isTimeout = Boolean(options.isTimeout);
    this.isCancelled = Boolean(options.isCancelled);
    this.isNetworkError = options.status == null;
    this.retryAfterSeconds = options.retryAfterSeconds;
  }
}

function isNativeBody(body: unknown): body is BodyInit {
  return (
    typeof body === 'string'
    || (typeof FormData !== 'undefined' && body instanceof FormData)
    || (typeof URLSearchParams !== 'undefined' && body instanceof URLSearchParams)
    || (typeof Blob !== 'undefined' && body instanceof Blob)
    || (typeof ArrayBuffer !== 'undefined' && body instanceof ArrayBuffer)
    || (typeof ArrayBuffer !== 'undefined' && ArrayBuffer.isView(body))
  );
}

function shouldJsonSerializeBody(body: unknown): boolean {
  return body != null && !isNativeBody(body);
}

function isJsonResponse(contentType: string): boolean {
  return /(^|[\s;])application\/json($|[\s;])/.test(contentType)
    || contentType.includes('application/problem+json')
    || /\+json($|[\s;])/.test(contentType);
}

function isTextResponse(contentType: string): boolean {
  return contentType.startsWith('text/');
}

function shouldRetry(method: string, err: ApiRequestError): boolean {
  if (method !== 'GET' || err.isCancelled) return false;
  return err.isNetworkError || err.isTimeout || [429, 502, 503, 504].includes(err.status || 0);
}

function retryDelayMs(attempt: number, retryAfter?: number): number {
  if (retryAfter !== undefined && Number.isFinite(retryAfter)) return Math.min(5000, Math.max(0, retryAfter * 1000));
  const base = attempt === 0 ? 150 : 450;
  const jitter = typeof crypto !== 'undefined' && crypto.getRandomValues
    ? crypto.getRandomValues(new Uint8Array(1))[0] % 75
    : Math.floor(Math.random() * 75);
  return base + jitter;
}

function createAbortError(message = 'Request cancelled'): Error {
  return typeof DOMException !== 'undefined'
    ? new DOMException(message, 'AbortError')
    : Object.assign(new Error(message), { name: 'AbortError' });
}

function retryAfterSeconds(err: ApiRequestError): number | undefined {
  const value = err.retryAfterSeconds;
  return Number.isFinite(value) ? value : undefined;
}

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) return Promise.reject(signal.reason || createAbortError());
  if (ms <= 0) return Promise.resolve();
  return new Promise((resolve, reject) => {
    let settled = false;
    const cleanup = () => signal?.removeEventListener('abort', onAbort);
    const finish = () => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve();
    };
    const onAbort = () => {
      if (settled) return;
      settled = true;
      clearTimeout(id);
      cleanup();
      reject(signal?.reason || createAbortError());
    };
    const id = setTimeout(finish, ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

function parseJsonText(text: string, url: string, status: number): unknown {
  try {
    return JSON.parse(text);
  } catch (parseError) {
    throw new ApiRequestError('API response contained invalid JSON', {
      url,
      status,
      cause: parseError,
    });
  }
}

export function isApiEnvelope(payload: unknown): payload is ApiEnvelope {
  if (!payload || typeof payload !== 'object') return false;
  const record = payload as Record<string, unknown>;
  return 'data' in record && 'error' in record;
}

function unwrapEnvelope<T>(payload: unknown, url = buildApiUrl(''), status?: number): T {
  if (isApiEnvelope(payload)) {
    if (payload.error === null || payload.error === undefined || payload.error === false) {
      return payload.data as T;
    }
    throw new ApiRequestError(errorMessageFromPayload(payload, 'API returned an error envelope'), {
      url,
      status,
      cause: payload.error,
    });
  }
  return payload as T;
}

function errorMessageFromPayload(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== 'object') return fallback;
  const record = payload as Record<string, unknown>;
  const detail = record.detail;
  const message = record.message;
  const error = record.error;
  const errors = record.errors;
  const title = record.title;
  const reason = record.reason;
  for (const value of [detail, message, error, errors, title, reason]) {
    if (typeof value === 'string' && value.trim()) return value;
    if (Array.isArray(value)) {
      const firstText = value.find((item) => typeof item === 'string' && item.trim());
      if (typeof firstText === 'string') return firstText;
      const firstObject = value.find((item) => item && typeof item === 'object') as Record<string, unknown> | undefined;
      for (const nestedValue of [firstObject?.message, firstObject?.detail, firstObject?.msg]) {
        if (typeof nestedValue === 'string' && nestedValue.trim()) return nestedValue;
      }
    }
    if (value && typeof value === 'object') {
      const nested = value as Record<string, unknown>;
      for (const nestedValue of [nested.message, nested.detail, nested.code]) {
        if (typeof nestedValue === 'string' && nestedValue.trim()) return nestedValue;
      }
    }
  }
  return fallback;
}

function copyHeaders(input?: HeadersInit): Headers {
  const headers = new Headers();
  if (!input) return headers;
  try {
    new Headers(input).forEach((value, key) => {
      if (value != null && key) headers.set(key, value);
    });
  } catch {
    // Invalid caller-supplied headers should not crash request construction.
  }
  return headers;
}

function createAbortController(timeoutMs: number, upstreamSignal?: AbortSignal): { controller: AbortController; cleanup: () => void; wasTimeout: () => boolean; wasUpstreamAbort: () => boolean } {
  const controller = new AbortController();
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  let timeoutTriggered = false;
  let upstreamAbortTriggered = false;

  const abortFromUpstream = () => {
    upstreamAbortTriggered = true;
    if (!controller.signal.aborted) controller.abort(upstreamSignal?.reason);
  };

  if (upstreamSignal?.aborted) {
    abortFromUpstream();
  } else if (upstreamSignal) {
    upstreamSignal.addEventListener('abort', abortFromUpstream, { once: true });
  }

  if (timeoutMs > 0) {
    timeoutId = setTimeout(() => {
      timeoutTriggered = true;
      if (!controller.signal.aborted) controller.abort(createAbortError('Request timed out'));
    }, timeoutMs);
  }

  return {
    controller,
    cleanup: () => {
      if (timeoutId) clearTimeout(timeoutId);
      upstreamSignal?.removeEventListener('abort', abortFromUpstream);
    },
    wasTimeout: () => timeoutTriggered,
    wasUpstreamAbort: () => upstreamAbortTriggered,
  };
}

export async function apiFetchRaw<T = unknown>(
  path: string,
  options: ApiFetchOptions = {}
): Promise<T> {
  return requestWithRetry<T>(path, options, false);
}

export async function apiFetch<T = unknown>(
  path: string,
  options: ApiFetchOptions = {}
): Promise<T> {
  return requestWithRetry<T>(path, options, true);
}

export async function apiFetchEnvelope<T = unknown, M extends Record<string, unknown> = Record<string, unknown>>(
  path: string,
  options: ApiFetchOptions = {}
): Promise<ApiEnvelope<T, M>> {
  const payload = await apiFetchRaw<unknown>(path, options);
  if (!isApiEnvelope(payload) || !payload.meta || typeof payload.meta !== 'object') {
    throw new ApiRequestError('API response did not contain the expected envelope', {
      url: buildApiUrl(path),
    });
  }
  return payload as ApiEnvelope<T, M>;
}

async function requestWithRetry<T>(
  path: string,
  options: ApiFetchOptions,
  unwrap: boolean
): Promise<T> {
  if (options.signal?.aborted) {
    throw new ApiRequestError('API request cancelled', {
      url: buildApiUrl(path),
      cause: options.signal.reason,
      isCancelled: true,
    });
  }
  const method = options.method || 'GET';
  const normalizedMethod = String(method || 'GET').trim().toUpperCase() || 'GET';
  const requestedAttempts = Number(options.maxAttempts);
  const maxAttempts = normalizedMethod === 'GET'
    ? Number.isFinite(requestedAttempts) ? Math.min(3, Math.max(1, Math.round(requestedAttempts))) : 3
    : 1;

  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      return await apiFetchOnce<T>(path, options, normalizedMethod, unwrap);
    } catch (err) {
      if (!(err instanceof ApiRequestError) || attempt >= maxAttempts - 1 || !shouldRetry(normalizedMethod, err)) {
        throw err;
      }
      try {
        await wait(retryDelayMs(attempt, retryAfterSeconds(err)), options.signal);
      } catch (waitErr) {
        throw new ApiRequestError('API request cancelled', {
          url: buildApiUrl(path),
          cause: waitErr,
          isCancelled: true,
        });
      }
    }
  }

  throw new ApiRequestError('API request failed', { url: buildApiUrl(path) });
}


function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue) return undefined;
  const seconds = Number(headerValue);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds;
  const retryAt = Date.parse(headerValue);
  if (!Number.isFinite(retryAt)) return undefined;
  return Math.max(0, Math.ceil((retryAt - Date.now()) / 1000));
}

async function apiFetchOnce<T>(
  path: string,
  options: ApiFetchOptions,
  normalizedMethod: string,
  unwrap: boolean
): Promise<T> {
  const url = buildApiUrl(path);
  const { body: inputBody, headers: inputHeaders, timeoutMs = 15000, maxAttempts: _maxAttempts, signal: upstreamSignal, ...requestInit } = options;
  const timeoutNumber = Number(timeoutMs);
  const safeTimeoutMs = Number.isFinite(timeoutNumber) && timeoutNumber > 0
    ? Math.min(60_000, Math.max(1_000, timeoutNumber))
    : 0;
  const { controller, cleanup, wasTimeout, wasUpstreamAbort } = createAbortController(safeTimeoutMs, upstreamSignal);

  const headers = copyHeaders(inputHeaders);
  const hasBody = inputBody != null;
  const jsonBody = shouldJsonSerializeBody(inputBody);
  const body = hasBody
    ? jsonBody
      ? JSON.stringify(inputBody)
      : inputBody
    : undefined;

  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json, text/plain;q=0.9, */*;q=0.8');
  }

  if (hasBody && jsonBody && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  try {
    const response = await fetch(url, {
      ...requestInit,
      signal: controller.signal,
      credentials: requestInit.credentials ?? 'include',
      headers,
      method: normalizedMethod,
      body: hasBody ? (body as BodyInit | undefined) : undefined,
    });

    if (response.status === 204 || response.status === 205) {
      return undefined as T;
    }

    const contentType = (response.headers.get('content-type') || '').toLowerCase();
    const text = await response.text();

    if (!response.ok) {
      const parsedError = text && isJsonResponse(contentType)
        ? parseJsonText(text, url, response.status)
        : null;
      const message = errorMessageFromPayload(parsedError, text || response.statusText);
      throw new ApiRequestError(`API ${response.status}: ${message}`, {
        url,
        status: response.status,
        cause: parsedError,
        retryAfterSeconds: parseRetryAfter(response.headers.get('Retry-After')),
      });
    }

    if (!text) return undefined as T;

    const parsedJson = isJsonResponse(contentType) ? parseJsonText(text, url, response.status) : null;

    if (isTextResponse(contentType)) {
      return text as unknown as T;
    }

    if (parsedJson !== null) {
      return unwrap ? unwrapEnvelope<T>(parsedJson, url, response.status) : parsedJson as T;
    }

    try {
      const fallbackJson = JSON.parse(text);
      return unwrap ? unwrapEnvelope<T>(fallbackJson, url, response.status) : fallbackJson as T;
    } catch {
      return text as unknown as T;
    }
  } catch (err) {
    if (err instanceof ApiRequestError) throw err;

    const isDomAbort = typeof DOMException !== 'undefined' && err instanceof DOMException && err.name === 'AbortError';
    const isAbort = isDomAbort || (typeof err === 'object' && err !== null && (err as { name?: string }).name === 'AbortError');
    const isTimeout = isAbort && wasTimeout();
    const isCancelled = isAbort && wasUpstreamAbort() && !isTimeout;
    throw new ApiRequestError(
      isTimeout ? 'API request timed out' : isCancelled ? 'API request cancelled' : 'API request failed',
      {
        url,
        cause: err,
        isTimeout,
        isCancelled,
      }
    );
  } finally {
    cleanup();
  }
}
