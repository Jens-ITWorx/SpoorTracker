from __future__ import annotations
from pathlib import Path
REPOSITORY_ROOT=Path(__file__).resolve().parents[3]; CONFIGS=("nginx.conf","nginx.single.conf")

def test_nginx_configs_enforce_csp_on_header_override_locations()->None:
    for name in CONFIGS:
        text=(REPOSITORY_ROOT/name).read_text(encoding="utf-8"); assert "set $spoortracker_csp" in text,name; assert text.count("add_header Content-Security-Policy $spoortracker_csp always;")>=9,name; assert "default-src 'self'" in text,name; assert "script-src 'self'" in text,name; assert "object-src 'none'" in text,name; assert "frame-ancestors 'self'" in text,name; assert "connect-src 'self' ws: wss: https:" in text,name; assert "img-src 'self' data: blob: https:" in text,name
