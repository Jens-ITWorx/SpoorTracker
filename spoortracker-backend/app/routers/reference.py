"""Reference and manifest endpoints for the backend."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, PlainTextResponse

from ..api_response import envelope
from ..auth import AUTH_DB_PATH, require_admin
from ..config import DATA_DIR
from ..deps import profile_store, store, traindb
from ..gtfs import GTFSFeed
from ..reference_builder import build_reference_markdown, build_reference_payload, write_reference_docs
from ..schemas import get_examples_payload, get_schema_payload

router = APIRouter(tags=["reference"])


def _db_paths() -> list[str]:
    gtfs = GTFSFeed(data_dir=DATA_DIR)
    return [traindb.db_path, store.db_path, str(profile_store.db_path), AUTH_DB_PATH, gtfs.db_path]


@router.get('/api/meta/routes')
def meta_routes(request: Request):
    """Public route shape without exposing database filesystem metadata."""
    payload = build_reference_payload(request.app, [])
    return envelope(payload['routes'], entity='route_manifest', source='introspection', count=len(payload['routes']))


@router.get('/api/meta/databases', dependencies=[Depends(require_admin)])
def meta_databases(request: Request):
    payload = build_reference_payload(request.app, _db_paths())
    return envelope(payload['databases'], entity='database_manifest', source='introspection', count=len(payload['databases']))


@router.get('/api/meta/schema')
def meta_schema():
    payload = get_schema_payload()
    return envelope(payload, entity='schema_manifest', source='static', count=len(payload))


@router.get('/api/meta/examples')
def meta_examples():
    payload = get_examples_payload()
    return envelope(payload, entity='example_manifest', source='static', count=(len(payload.get('entities') or {}) + len(payload.get('endpoints') or {})))


@router.get('/api/meta/reference', dependencies=[Depends(require_admin)])
def meta_reference(request: Request):
    payload = build_reference_payload(request.app, _db_paths())
    return envelope(payload, entity='reference_manifest', source='introspection')


@router.get('/api/meta/reference/markdown', dependencies=[Depends(require_admin)])
def meta_reference_markdown(request: Request):
    payload = build_reference_payload(request.app, _db_paths())
    return PlainTextResponse(build_reference_markdown(payload))


@router.get('/api/meta/reference/file', dependencies=[Depends(require_admin)])
def meta_reference_file(request: Request):
    _, path = write_reference_docs(request.app, _db_paths())
    return FileResponse(str(path), media_type='text/markdown', filename=path.name)


@router.post('/api/meta/reference/rebuild', dependencies=[Depends(require_admin)])
def meta_reference_rebuild(request: Request):
    payload, path = write_reference_docs(request.app, _db_paths())
    return envelope({'ok': True, 'path': str(path), 'generated_at': payload['generated_at']}, entity='reference_rebuild', source='introspection')


def requestless_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
