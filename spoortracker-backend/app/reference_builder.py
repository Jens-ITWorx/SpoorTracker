"""SpoorTrack backend reference builder.
Genereert een machine- en mensleesbaar overzicht van routes, databases en projectstructuur.
"""
from __future__ import annotations

from pathlib import Path
from datetime import datetime, timezone
import inspect
import sqlite3
import json
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def _safe_columns(db_path: Path, table: str) -> list[dict]:
    cols = []
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        conn.close()
        for r in rows:
            cols.append({
                "name": r[1],
                "type": r[2],
                "notnull": bool(r[3]),
                "pk": bool(r[5]),
            })
    except Exception:
        pass
    return cols


def _safe_indexes(db_path: Path, table: str) -> list[dict]:
    indexes = []
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(f"PRAGMA index_list('{table}')").fetchall()
        for r in rows:
            idx_name = r[1]
            cols = conn.execute(f"PRAGMA index_info('{idx_name}')").fetchall()
            indexes.append({
                'name': idx_name,
                'unique': bool(r[2]),
                'columns': [c[2] for c in cols],
            })
        conn.close()
    except Exception:
        pass
    return indexes


def inspect_database(db_path: str | Path) -> dict:
    dbp = Path(db_path)
    result = {
        "path": str(dbp),
        "exists": dbp.exists(),
        "size_mb": round(dbp.stat().st_size / 1024 / 1024, 3) if dbp.exists() else 0,
        "tables": [],
    }
    if not dbp.exists():
        return result
    try:
        conn = sqlite3.connect(str(dbp))
        conn.row_factory = sqlite3.Row
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        for row in tables:
            table = row['name']
            count = None
            try:
                count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            except Exception:
                pass
            result['tables'].append({
                'name': table,
                'row_count': count,
                'columns': _safe_columns(dbp, table),
                'indexes': _safe_indexes(dbp, table),
            })
        conn.close()
    except Exception as exc:
        result['error'] = str(exc)
    return result


def _route_parameters(route: Any) -> list[dict]:
    params = []
    dependant = getattr(route, 'dependant', None)
    if not dependant:
        return params
    buckets = [
        ('path', getattr(dependant, 'path_params', []) or []),
        ('query', getattr(dependant, 'query_params', []) or []),
        ('header', getattr(dependant, 'header_params', []) or []),
        ('cookie', getattr(dependant, 'cookie_params', []) or []),
    ]
    seen = set()
    for location, candidates in buckets:
        for param in candidates:
            name = getattr(param, 'name', None)
            if not name or name in seen:
                continue
            seen.add(name)
            field = getattr(param, 'field_info', None)
            default = getattr(field, 'default', None) if field is not None else None
            annotation = getattr(getattr(param, 'type_', None), '__name__', None) or str(getattr(param, 'type_', 'any'))
            params.append({
                'name': name,
                'in': location,
                'required': bool(getattr(param, 'required', False)),
                'type': annotation,
                'default': default,
            })
    return params


def build_routes_manifest(app: Any) -> list[dict]:
    routes = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for registered_route in app.routes:
        # FastAPI 0.134+ keeps included APIRouters as lazy wrappers instead of
        # copying every route into ``app.routes``.  Their effective contexts
        # carry the fully resolved prefix, tags and dependencies that the
        # runtime uses, so expand those wrappers for introspection while
        # retaining compatibility with regular Starlette/FastAPI routes.
        effective_contexts = getattr(registered_route, 'effective_route_contexts', None)
        candidates = effective_contexts() if callable(effective_contexts) else (registered_route,)
        for route in candidates:
            if not getattr(route, 'path', None):
                continue
            methods = sorted(m for m in (getattr(route, 'methods', None) or []) if m not in {'HEAD', 'OPTIONS'})
            endpoint = getattr(route, 'endpoint', None)
            summary = getattr(route, 'summary', None) or (inspect.getdoc(endpoint).splitlines()[0] if endpoint and inspect.getdoc(endpoint) else '')
            key = (route.path, tuple(methods))
            if key in seen:
                continue
            seen.add(key)
            routes.append({
                'path': route.path,
                'methods': methods,
                'name': getattr(route, 'name', ''),
                'summary': summary,
                'tags': getattr(route, 'tags', []) or [],
                'parameters': _route_parameters(route),
            })
    routes.sort(key=lambda r: (r['path'], ','.join(r['methods'])))
    return routes


def build_project_tree(base: Path | None = None) -> list[str]:
    base = base or ROOT
    lines = []
    include_dirs = {'app', 'docs'}
    include_files = {'docker-compose.yml', 'Dockerfile', 'requirements.txt', 'README_UNRAID.md'}
    for p in sorted(base.rglob('*')):
        rel = p.relative_to(base)
        if rel.parts and rel.parts[0] not in include_dirs and rel.name not in include_files:
            continue
        if '__pycache__' in rel.parts:
            continue
        if p.is_dir():
            continue
        lines.append(str(rel))
    return lines


def _entity_relationships() -> list[dict]:
    return [
        {'from': 'map.live', 'to': 'train', 'type': 'returns_many'},
        {'from': 'board.national', 'to': 'train', 'type': 'returns_many'},
        {'from': 'planner.advanced', 'to': 'journey', 'type': 'returns_many'},
        {'from': 'journey', 'to': 'train', 'type': 'contains_segments'},
        {'from': 'stations.page', 'to': 'station_page', 'type': 'returns_one'},
        {'from': 'vehicle.page', 'to': 'vehicle_page', 'type': 'returns_one'},
        {'from': 'user.personal_dashboard', 'to': 'user_trip', 'type': 'contains_recent_trips'},
    ]


def build_reference_payload(app: Any, database_paths: list[str | Path]) -> dict:
    generated_at = datetime.now(timezone.utc).isoformat()
    try:
        from .schemas import get_schema_payload, get_examples_payload
        schemas = get_schema_payload()
        examples = get_examples_payload()
    except Exception:
        schemas = {}
        examples = {}
    return {
        'generated_at': generated_at,
        'routes': build_routes_manifest(app),
        'databases': [inspect_database(p) for p in database_paths],
        'schemas': schemas,
        'examples': examples,
        'project_files': build_project_tree(),
        'relationships': _entity_relationships(),
    }


def build_reference_markdown(payload: dict) -> str:
    parts: list[str] = []
    parts.append('# SpoorTracker Backend Reference')
    parts.append('')
    parts.append(f"Generated at: `{payload.get('generated_at', '')}`")
    parts.append('')
    parts.append('## API routes')
    parts.append('')
    for route in payload.get('routes', []):
        methods = ', '.join(route.get('methods') or [])
        summary = route.get('summary') or ''
        parts.append(f"### `{methods}` `{route['path']}`")
        if summary:
            parts.append(summary)
        if route.get('parameters'):
            parts.append('')
            parts.append('Parameters:')
            for param in route['parameters']:
                req = 'required' if param.get('required') else 'optional'
                default = param.get('default')
                default_suffix = f", default={default}" if default not in (None, Ellipsis) else ''
                parts.append(f"- `{param['name']}` in `{param['in']}` — `{param.get('type') or 'any'}` ({req}{default_suffix})")
        parts.append('')
    parts.append('## Canonical schemas')
    parts.append('')
    for name, schema in (payload.get('schemas') or {}).items():
        parts.append(f"### `{name}`")
        if schema.get('description'):
            parts.append(schema['description'])
        props = schema.get('properties') or {}
        required = set(schema.get('required') or [])
        for key, info in props.items():
            req = 'required' if key in required else 'optional'
            typ = info.get('type', 'any')
            if isinstance(typ, list):
                typ = ' | '.join(str(t) for t in typ)
            extra = f" — {info.get('description','')}" if info.get('description') else ''
            parts.append(f"- `{key}`: `{typ}` ({req}){extra}")
        parts.append('')
    parts.append('## Endpoint examples')
    parts.append('')
    endpoint_examples = ((payload.get('examples') or {}).get('endpoints') or {})
    for path, example in endpoint_examples.items():
        parts.append(f"### `{path}`")
        parts.append('')
        parts.append('Request example:')
        parts.append(f"- `{example.get('request')}`")
        parts.append('')
        parts.append('Response example:')
        parts.append('```json')
        parts.append(str(example.get('response')).replace("'", '"'))
        parts.append('```')
        parts.append('')
    parts.append('## Entity relationships')
    parts.append('')
    for rel in payload.get('relationships', []):
        parts.append(f"- `{rel['from']}` → `{rel['to']}` ({rel['type']})")
    parts.append('')
    parts.append('## Databases')
    parts.append('')
    for db in payload.get('databases', []):
        parts.append(f"### {Path(db['path']).name}")
        parts.append('')
        parts.append(f"- Path: `{db['path']}`")
        parts.append(f"- Exists: `{db['exists']}`")
        parts.append(f"- Size (MB): `{db['size_mb']}`")
        parts.append('')
        for table in db.get('tables', []):
            parts.append(f"#### Table `{table['name']}`")
            parts.append('')
            parts.append(f"- Rows: `{table.get('row_count')}`")
            for col in table.get('columns', []):
                flags = []
                if col.get('pk'):
                    flags.append('PK')
                if col.get('notnull'):
                    flags.append('NOT NULL')
                suffix = f" ({', '.join(flags)})" if flags else ''
                parts.append(f"  - `{col['name']}` `{col['type']}`{suffix}")
            idxs = table.get('indexes', []) or []
            if idxs:
                parts.append('- Indexes:')
                for idx in idxs:
                    uniq = ' unique' if idx.get('unique') else ''
                    cols = ', '.join(idx.get('columns') or [])
                    parts.append(f"  - `{idx['name']}`{uniq}: `{cols}`")
            parts.append('')
    parts.append('## Project files')
    parts.append('')
    for file in payload.get('project_files', []):
        parts.append(f"- `{file}`")
    parts.append('')
    return '\n'.join(parts)


def write_reference_docs(app: Any, database_paths: list[str | Path], output_file: str | Path | None = None) -> tuple[dict, Path]:
    payload = build_reference_payload(app, database_paths)
    md = build_reference_markdown(payload)
    out = Path(output_file) if output_file else ROOT / 'docs' / 'backend-reference.md'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding='utf-8')
    return payload, out
