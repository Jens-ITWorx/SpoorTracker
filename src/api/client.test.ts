import { describe, it, expect, vi, beforeEach, afterAll } from 'vitest';
import { apiFetch, apiFetchEnvelope, apiFetchRaw } from './fetch';
import { api, toQueryString } from './client';

const originalFetch = globalThis.fetch;

function mockFetch() {
  return vi.mocked(globalThis.fetch);
}

function jsonResponse(payload: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(payload), {
    status: init.status ?? 200,
    statusText: init.statusText,
    headers: { 'content-type': 'application/json', ...Object.fromEntries(new Headers(init.headers).entries()) },
  });
}

function textResponse(text: string, init: ResponseInit = {}) {
  return new Response(text, {
    status: init.status ?? 200,
    statusText: init.statusText,
    headers: { 'content-type': 'text/plain', ...Object.fromEntries(new Headers(init.headers).entries()) },
  });
}

function firstRequestInit(): RequestInit {
  const init = mockFetch().mock.calls[0]?.[1];
  if (!init) throw new Error('Expected fetch to be called with RequestInit');
  return init;
}

beforeEach(() => {
  globalThis.fetch = vi.fn<typeof fetch>();
});

afterAll(() => {
  globalThis.fetch = originalFetch;
});

describe('apiFetch', () => {
  it('unwraps data from envelope', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ meta: {}, data: { trains: [1, 2, 3] }, error: null }));

    const result = await apiFetch<{ trains: number[] }>('/api/board/national');
    expect(result.trains).toEqual([1, 2, 3]);
  });



  it('preserves the full envelope with apiFetchRaw', async () => {
    const payload = { meta: { source: 'runtime', provenance: { contract: 'runtime_observability_v1' } }, data: { ok: true }, error: null };
    mockFetch().mockResolvedValueOnce(jsonResponse(payload));

    const result = await apiFetchRaw<typeof payload>('/api/envelope');

    expect(result.meta.source).toBe('runtime');
    expect(result.data.ok).toBe(true);
  });

  it('validates envelopes with apiFetchEnvelope', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ meta: { count: 1 }, data: [{ id: 1 }], error: null }));

    const result = await apiFetchEnvelope<Array<{ id: number }>, { count: number }>('/api/envelope-list');

    expect(result.meta.count).toBe(1);
    expect(result.data[0].id).toBe(1);
  });

  it('does not unwrap ordinary domain objects that happen to contain data', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ data: { nested: true }, count: 1, meta: { domain: 'custom' } }));

    const result = await apiFetch<{ data: { nested: boolean }; count: number }>('/api/domain-object');

    expect(result.count).toBe(1);
    expect(result.data.nested).toBe(true);
  });




  it('builds stable trimmed query strings for cache-friendly requests', () => {
    expect(toQueryString({ b: '  Brussel  ', a: 'Gent', empty: '', when: new Date('2026-06-09T10:00:00.000Z') }))
      .toBe('a=Gent&b=Brussel&when=2026-06-09T10%3A00%3A00.000Z');
  });


  it('serializes array query params deterministically and drops blank entries', () => {
    expect(toQueryString({ z: ['IC', '  ', 'S'], a: 3, nil: null, empty: '' }))
      .toBe('a=3&z=IC&z=S');
  });

  it('uses the backend analytics endpoint for report analytics fallback', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ data: [], meta: {} }));

    await api.reports.analytics({ view: 'delay_by_hour', from_date: '2026-06-01', to_date: '2026-06-17' });

    const url = String(mockFetch().mock.calls[0]?.[0] ?? '');
    expect(url).toContain('/api/analytics?');
    expect(url).not.toContain('/api/reports/analytics');
  });



  it('drops invalid query values and deduplicates array entries', () => {
    expect(toQueryString({ a: ['IC', 'IC', '  S  ', '', Number.NaN], when: new Date('invalid'), nested: { nope: true } as never }))
      .toBe('a=IC&a=S');
  });

  it('keeps vendor json content types parseable through fallback JSON handling', async () => {
    mockFetch().mockResolvedValueOnce(new Response(JSON.stringify({ data: { ok: true }, error: null }), {
      status: 200,
      headers: { 'content-type': 'application/vnd.spoortracker+json' },
    }));

    const result = await apiFetch<{ ok: boolean }>('/api/vendor-json');
    expect(result.ok).toBe(true);
  });

  it('keeps retry-after zero as an immediate bounded retry delay', async () => {
    mockFetch()
      .mockResolvedValueOnce(textResponse('busy', { status: 429, statusText: 'Too Many Requests', headers: { 'Retry-After': '0' } }))
      .mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    const result = await apiFetch<{ ok: boolean }>('/api/retry-after-zero');

    expect(result.ok).toBe(true);
    expect(globalThis.fetch).toHaveBeenCalledTimes(2);
  });

  it('retries GET 429 responses and respects retry-after metadata', async () => {
    mockFetch()
      .mockResolvedValueOnce(textResponse('Te veel requests', { status: 429, statusText: 'Too Many Requests', headers: { 'Retry-After': '0' } }))
      .mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    const result = await apiFetch<{ ok: boolean }>('/api/retry-429');

    expect(result.ok).toBe(true);
    expect(globalThis.fetch).toHaveBeenCalledTimes(2);
  });

  it('throws on backend error envelopes even when HTTP status is 200', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ meta: {}, data: null, error: { code: 'bad_request', message: 'Contractfout' } }));

    await expect(apiFetch('/api/error-envelope')).rejects.toThrowError('Contractfout');
  });

  it('throws ApiError on HTTP error', async () => {
    mockFetch().mockResolvedValueOnce(textResponse('Server error', { status: 500, statusText: 'Server Error' }));

    await expect(apiFetch('/api/test')).rejects.toThrowError('API 500');
  });

  it('retries transient GET network errors before failing', async () => {
    mockFetch()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));

    await expect(apiFetch('/api/retry-test')).rejects.toThrowError('API request failed');
    expect(globalThis.fetch).toHaveBeenCalledTimes(3);
  });

  it('supports one-attempt requests for latency-sensitive surfaces', async () => {
    mockFetch().mockRejectedValueOnce(new TypeError('Failed to fetch'));

    await expect(apiFetch('/api/fast-fail', { maxAttempts: 1 })).rejects.toThrowError('API request failed');

    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
  });

  it('retries transient GET 503 responses and keeps typed JSON handling', async () => {
    mockFetch()
      .mockResolvedValueOnce(textResponse('warming up', { status: 503, statusText: 'Service Unavailable' }))
      .mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    const result = await apiFetch<{ ok: boolean }>('/api/retry-503');

    expect(result.ok).toBe(true);
    expect(globalThis.fetch).toHaveBeenCalledTimes(2);
  });

  it('does not retry POST network errors', async () => {
    mockFetch()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));

    await expect(apiFetch('/api/retry-test', { method: 'POST', body: { ok: true } })).rejects.toThrowError('API request failed');
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
  });

  it('serializes JSON bodies once and sets the JSON content type', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    await apiFetch('/api/body', { method: 'POST', body: { name: 'Gent' } });

    const init = firstRequestInit();
    expect(init.body).toBe(JSON.stringify({ name: 'Gent' }));
    expect((init.headers as Headers).get('Content-Type')).toBe('application/json');
  });

  it('does not double stringify pre-serialized string bodies', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    const body = JSON.stringify({ name: 'Gent' });
    await apiFetch('/api/body', { method: 'PUT', body });

    const init = firstRequestInit();
    expect(init.body).toBe(body);
    expect(init.body).not.toBe(JSON.stringify(body));
    expect((init.headers as Headers).has('Content-Type')).toBe(false);
  });

  it('keeps FormData bodies untouched', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    const body = new FormData();
    body.append('name', 'Gent');
    await apiFetch('/api/form', { method: 'POST', body });

    const init = firstRequestInit();
    expect(init.body).toBe(body);
    expect((init.headers as Headers).has('Content-Type')).toBe(false);
  });

  it('preserves RequestInit options such as cache and custom headers', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ data: { ok: true }, error: null }));

    await apiFetch('/api/no-store', { cache: 'no-store', headers: { 'X-Client-Id': 'frontend-test' } });

    const init = firstRequestInit();
    expect(init.cache).toBe('no-store');
    expect((init.headers as Headers).get('X-Client-Id')).toBe('frontend-test');
  });



  it('does not retry caller-cancelled requests', async () => {
    const controller = new AbortController();
    mockFetch().mockImplementationOnce((_url, init) => {
      controller.abort();
      return Promise.reject(new DOMException('Aborted', 'AbortError'));
    });

    await expect(apiFetch('/api/cancelled', { signal: controller.signal })).rejects.toThrowError('cancelled');
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
  });

  it('uses JSON error messages when available', async () => {
    mockFetch().mockResolvedValueOnce(jsonResponse({ detail: 'Station ontbreekt' }, { status: 400, statusText: 'Bad Request' }));

    await expect(apiFetch('/api/error')).rejects.toThrowError('API 400: Station ontbreekt');
  });
});
