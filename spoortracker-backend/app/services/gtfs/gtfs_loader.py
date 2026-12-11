
"""GTFS loader orchestrator (safe wrapper layer)"""

from . import gtfs_parser, gtfs_indexer, gtfs_cache

# --- LOAD / PARSE ---

def parse_gtfs(*args, **kwargs):
    return gtfs_parser.parse_gtfs(*args, **kwargs)


# --- INDEX ---

def build_indexes(*args, **kwargs):
    return gtfs_indexer.build_indexes(*args, **kwargs)


# --- CACHE ---

def ensure_gtfs_loaded(*args, **kwargs):
    return gtfs_cache.ensure_gtfs_loaded(*args, **kwargs)


def refresh_gtfs(*args, **kwargs):
    return gtfs_cache.refresh_gtfs(*args, **kwargs)
