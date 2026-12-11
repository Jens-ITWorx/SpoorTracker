from fastapi.testclient import TestClient

from app.build_info import VERSION
from app.main import app


def test_backend_sets_defensive_headers_on_api_responses():
    with TestClient(app) as client:
        response = client.get('/api/auth/me')

    assert response.status_code == 200
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['x-frame-options'] == 'SAMEORIGIN'
    assert response.headers['referrer-policy'] == 'strict-origin-when-cross-origin'
    assert 'geolocation=()' in response.headers['permissions-policy']
    assert response.headers['cache-control'] == 'no-store'


def test_backend_sets_no_store_on_health():
    with TestClient(app) as client:
        response = client.get('/health')

    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'


def test_rate_limit_response_keeps_defensive_headers(monkeypatch):
    # Force the middleware path that returns directly without call_next.
    monkeypatch.setenv('ENABLE_RATE_LIMIT', 'true')
    from app import main as main_module

    original_enabled = main_module._rate_limit_enabled
    original_limiter = main_module._rate_limiter
    main_module._rate_limit_enabled = True
    main_module._rate_limiter = main_module._RateLimiter(rpm=10)
    try:
        with TestClient(app) as client:
            responses = [client.get('/api/auth/me', headers={'X-Client-Id': 'rate-limit-test'}) for _ in range(12)]
        limited = [response for response in responses if response.status_code == 429]
        assert limited
        response = limited[-1]
        assert response.headers['x-content-type-options'] == 'nosniff'
        assert response.headers['x-frame-options'] == 'SAMEORIGIN'
        assert response.headers['cache-control'] == 'no-store'
        assert response.headers['x-spoortrack-version'] == VERSION
    finally:
        main_module._rate_limit_enabled = original_enabled
        main_module._rate_limiter = original_limiter


def test_rate_limit_headers_on_successful_requests(monkeypatch):
    # When rate limiting is enabled, even non-throttled responses should expose
    # the active categorized quota scope and current remaining quota.
    monkeypatch.setenv('ENABLE_RATE_LIMIT', 'true')
    from app import main as main_module

    original_enabled = main_module._rate_limit_enabled
    original_limiter = main_module._rate_limiter
    main_module._rate_limit_enabled = True
    main_module._rate_limiter = main_module._RateLimiter(rpm=10)
    try:
        with TestClient(app) as client:
            response = client.get('/api/auth/me', headers={'X-Client-Id': 'rate-limit-success'})

        assert response.status_code == 200
        assert response.headers['x-rate-limit-rpm'] == '10'
        assert response.headers['x-rate-limit-scope'] == 'api'
        assert int(response.headers['x-rate-limit-remaining']) == 9
        assert response.headers['x-content-type-options'] == 'nosniff'
        assert response.headers['x-frame-options'] == 'SAMEORIGIN'
        assert response.headers['cache-control'] == 'no-store'
    finally:
        main_module._rate_limit_enabled = original_enabled
        main_module._rate_limiter = original_limiter


def test_rate_limiter_prunes_empty_clients():
    from app.main import _RateLimiter

    limiter = _RateLimiter(rpm=120)
    assert limiter.is_allowed('client-a')
    # Simulate an old one-off client and force a prune window.
    limiter._store[('client-a', 'api')].clear()
    limiter._last_prune = 0
    assert limiter.is_allowed('client-b')
    stats = limiter.stats()
    assert stats['clients_tracked'] == 1
    assert stats['requests_tracked'] == 1


def test_normal_api_traffic_does_not_consume_admin_quota():
    from app.main import _RateLimiter

    limiter = _RateLimiter(rpm=120)
    for _ in range(120):
        assert limiter.is_allowed('same-browser', '/api/map/live')

    allowed, limit, remaining = limiter.consume_request('same-browser', '/api/admin/users')

    assert allowed is True
    assert limit == 60
    assert remaining == 59


def test_rotating_invalid_credentials_share_the_client_ip_quota():
    from app import main as main_module

    original_enabled = main_module._rate_limit_enabled
    original_limiter = main_module._rate_limiter
    main_module._rate_limit_enabled = True
    main_module._rate_limiter = main_module._RateLimiter(rpm=10)
    try:
        with TestClient(app) as client:
            responses = [
                client.get('/api/auth/me', headers={'Authorization': f'Bearer invalid-{index}'})
                for index in range(12)
            ]
        assert responses[-1].status_code == 429
        assert main_module._rate_limiter.stats()['clients_tracked'] == 1
    finally:
        main_module._rate_limit_enabled = original_enabled
        main_module._rate_limiter = original_limiter
