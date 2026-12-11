from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .provenance import build_provenance


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def envelope(
    data: Any,
    *,
    entity: str | None = None,
    filters: dict[str, Any] | None = None,
    source: str | None = None,
    includes: list[str] | None = None,
    count: int | None = None,
    execution_ms: int | None = None,
    provenance: dict[str, Any] | None = None,
    contract: str | None = None,
) -> dict[str, Any]:
    if count is None:
        if isinstance(data, (list, tuple, set)):
            count = len(data)
        elif data is None:
            count = 0
        else:
            count = 1
    meta: dict[str, Any] = {
        'timestamp': utc_now_iso(),
        'count': count,
        'filters': filters or {},
    }
    if entity:
        meta['entity'] = entity
    if source:
        meta['source'] = source
    if includes:
        meta['includes'] = includes
    if execution_ms is not None:
        meta['execution_ms'] = execution_ms
    if provenance is None and source:
        provenance = build_provenance(
            source=source,
            count=count,
            contract=contract or entity or 'api_envelope',
            data_status='empty' if count == 0 else 'recent',
            freshness='static' if source == 'guest' else None,
            quality='empty' if count == 0 else None,
            notes=[f"entity={entity}"] if entity else [],
        )
    if provenance is not None:
        meta['provenance'] = provenance
        meta.setdefault('freshness', provenance.get('freshness'))
        meta.setdefault('quality', provenance.get('quality'))
        meta.setdefault('generated_at', provenance.get('generated_at'))
    return {'meta': meta, 'data': data, 'error': None}


def error_envelope(
    code: str,
    message: str,
    *,
    status_code: int = 400,
    entity: str | None = None,
    filters: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], int]:
    payload = envelope(None, entity=entity, filters=filters, count=0)
    payload['error'] = {'code': code, 'message': message}
    return payload, status_code
