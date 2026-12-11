from __future__ import annotations

import json
import math
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .config import DATA_DIR

RAIL_SNAP_ENABLED = os.environ.get("RAIL_SNAP_ENABLED", "true").lower() not in {"0", "false", "no", "off"}
RAIL_SNAP_ONLINE_FALLBACK = os.environ.get("RAIL_SNAP_ONLINE_FALLBACK", "false").lower() in {"1", "true", "yes", "on"}
RAIL_SNAP_MAX_DISTANCE_M = float(os.environ.get("RAIL_SNAP_MAX_DISTANCE_M", "450"))
RAIL_SNAP_GRID_DEG = float(os.environ.get("RAIL_SNAP_GRID_DEG", "0.02"))
RAIL_CACHE_PATH = DATA_DIR / "rail_geometry.json"
RAIL_CACHE_MAX_AGE_S = int(os.environ.get("RAIL_CACHE_MAX_AGE_S", str(30 * 24 * 3600)))
OVERPASS_URL = os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
OVERPASS_TIMEOUT_S = float(os.environ.get("OVERPASS_TIMEOUT", "45"))
OVERPASS_USER_AGENT = os.environ.get("OVERPASS_USER_AGENT", "SpoorTracker/rail-snap")


def _valid_coord(lat: Any, lon: Any) -> bool:
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except Exception:
        return False
    return 48.0 <= lat_f <= 53.7 and -0.8 <= lon_f <= 8.8 and not (abs(lat_f) < 1e-9 and abs(lon_f) < 1e-9)


def _project(lat: float, lon: float, ref_lat: float) -> tuple[float, float]:
    return lon * 111_320.0 * math.cos(math.radians(ref_lat)), lat * 110_540.0


def _unproject(x: float, y: float, ref_lat: float) -> tuple[float, float]:
    return y / 110_540.0, x / (111_320.0 * math.cos(math.radians(ref_lat)))


def _closest_on_segment(
    lat: float,
    lon: float,
    a: tuple[float, float],
    b: tuple[float, float],
) -> tuple[float, float, float]:
    ref_lat = (lat + a[0] + b[0]) / 3.0
    px, py = _project(lat, lon, ref_lat)
    ax, ay = _project(a[0], a[1], ref_lat)
    bx, by = _project(b[0], b[1], ref_lat)
    dx = bx - ax
    dy = by - ay
    length2 = dx * dx + dy * dy
    if length2 <= 0:
        sx, sy = ax, ay
    else:
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
        sx = ax + t * dx
        sy = ay + t * dy
    snapped_lat, snapped_lon = _unproject(sx, sy, ref_lat)
    distance_m = math.hypot(px - sx, py - sy)
    return snapped_lat, snapped_lon, distance_m


@dataclass(frozen=True)
class RailSegment:
    a: tuple[float, float]
    b: tuple[float, float]
    ref: str = ""


class RailSnapper:
    def __init__(self, cache_path: Path = RAIL_CACHE_PATH):
        self.cache_path = cache_path
        self._segments: list[RailSegment] | None = None
        self._grid: dict[tuple[int, int], list[RailSegment]] = {}
        self._bbox_cache: dict[tuple[int, int], list[RailSegment]] = {}

    def snap(self, lat: Any, lon: Any, *, max_distance_m: float = RAIL_SNAP_MAX_DISTANCE_M) -> dict[str, Any] | None:
        if not RAIL_SNAP_ENABLED or not _valid_coord(lat, lon):
            return None
        lat_f = float(lat)
        lon_f = float(lon)
        candidates = self._candidate_segments(lat_f, lon_f)
        if not candidates and RAIL_SNAP_ONLINE_FALLBACK:
            candidates = self._fetch_bbox_segments(lat_f, lon_f)
        best: tuple[float, float, float, RailSegment] | None = None
        for seg in candidates:
            snapped_lat, snapped_lon, distance_m = _closest_on_segment(lat_f, lon_f, seg.a, seg.b)
            if best is None or distance_m < best[2]:
                best = (snapped_lat, snapped_lon, distance_m, seg)
        if best is None or best[2] > max_distance_m:
            return None
        return {
            "lat": round(best[0], 6),
            "lon": round(best[1], 6),
            "distance_m": round(best[2], 1),
            "rail_ref": best[3].ref,
        }

    def has_geometry(self) -> bool:
        return bool(self._load_segments())

    def refresh_belgium_cache(self) -> dict[str, Any]:
        query = """
[out:json][timeout:90];
(
  way["railway"~"^(rail|light_rail)$"]["operator"~"Infrabel|SNCB|NMBS",i](49.45,2.45,51.55,6.45);
);
out geom;
"""
        payload = _overpass(query, timeout=max(90.0, OVERPASS_TIMEOUT_S))
        segments = _segments_from_overpass(payload)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "generated_at": time.time(),
            "source": "overpass_infrabel_belgium",
            "segment_count": len(segments),
            "segments": [
                {
                    "a": [round(seg.a[0], 7), round(seg.a[1], 7)],
                    "b": [round(seg.b[0], 7), round(seg.b[1], 7)],
                    "ref": seg.ref,
                }
                for seg in segments
            ],
        }
        self.cache_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        self._segments = segments
        self._build_grid(segments)
        return {"ok": True, "path": str(self.cache_path), "segment_count": len(segments)}

    def _candidate_segments(self, lat: float, lon: float) -> list[RailSegment]:
        segments = self._load_segments()
        if not segments:
            return []
        cell = self._cell(lat, lon)
        out: list[RailSegment] = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                out.extend(self._grid.get((cell[0] + dx, cell[1] + dy), []))
        return out

    def _load_segments(self) -> list[RailSegment]:
        if self._segments is not None:
            return self._segments
        if not self.cache_path.exists():
            self._segments = []
            return self._segments
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if time.time() - float(payload.get("generated_at") or 0) > RAIL_CACHE_MAX_AGE_S:
                self._segments = []
                return self._segments
            segments = [
                RailSegment((float(row["a"][0]), float(row["a"][1])), (float(row["b"][0]), float(row["b"][1])), str(row.get("ref") or ""))
                for row in payload.get("segments") or []
                if isinstance(row, dict)
            ]
        except Exception:
            segments = []
        self._segments = segments
        self._build_grid(segments)
        return self._segments

    def _build_grid(self, segments: Iterable[RailSegment]) -> None:
        self._grid = {}
        for seg in segments:
            for cell in self._segment_cells(seg):
                self._grid.setdefault(cell, []).append(seg)

    def _segment_cells(self, seg: RailSegment) -> set[tuple[int, int]]:
        min_lat = min(seg.a[0], seg.b[0])
        max_lat = max(seg.a[0], seg.b[0])
        min_lon = min(seg.a[1], seg.b[1])
        max_lon = max(seg.a[1], seg.b[1])
        a = self._cell(min_lat, min_lon)
        b = self._cell(max_lat, max_lon)
        return {(x, y) for x in range(a[0], b[0] + 1) for y in range(a[1], b[1] + 1)}

    def _cell(self, lat: float, lon: float) -> tuple[int, int]:
        return int(math.floor(lat / RAIL_SNAP_GRID_DEG)), int(math.floor(lon / RAIL_SNAP_GRID_DEG))

    def _fetch_bbox_segments(self, lat: float, lon: float) -> list[RailSegment]:
        cell = self._cell(lat, lon)
        if cell in self._bbox_cache:
            return self._bbox_cache[cell]
        delta = max(0.012, RAIL_SNAP_MAX_DISTANCE_M / 70_000.0 * 3)
        query = f"""
[out:json][timeout:25];
(
  way["railway"~"^(rail|light_rail)$"]({lat-delta},{lon-delta},{lat+delta},{lon+delta});
);
out geom;
"""
        try:
            segments = _segments_from_overpass(_overpass(query, timeout=OVERPASS_TIMEOUT_S))
        except Exception:
            segments = []
        self._bbox_cache[cell] = segments
        return segments


def _overpass(query: str, *, timeout: float) -> dict[str, Any]:
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    req = urllib.request.Request(
        OVERPASS_URL,
        data=body,
        headers={"User-Agent": OVERPASS_USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def _segments_from_overpass(payload: dict[str, Any]) -> list[RailSegment]:
    segments: list[RailSegment] = []
    for element in payload.get("elements") or []:
        if not isinstance(element, dict):
            continue
        tags = element.get("tags") or {}
        ref = str(tags.get("ref") or tags.get("name") or element.get("id") or "")
        points = [
            (float(p["lat"]), float(p["lon"]))
            for p in element.get("geometry") or []
            if isinstance(p, dict) and _valid_coord(p.get("lat"), p.get("lon"))
        ]
        for a, b in zip(points, points[1:]):
            segments.append(RailSegment(a, b, ref))
    return segments


_SNAPPER: RailSnapper | None = None


def get_rail_snapper() -> RailSnapper:
    global _SNAPPER
    if _SNAPPER is None:
        _SNAPPER = RailSnapper()
    return _SNAPPER


def snap_to_rail(lat: Any, lon: Any, *, max_distance_m: float = RAIL_SNAP_MAX_DISTANCE_M) -> dict[str, Any] | None:
    return get_rail_snapper().snap(lat, lon, max_distance_m=max_distance_m)


def rail_snap_geometry_available() -> bool:
    return get_rail_snapper().has_geometry()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Refresh or test SpoorTracker rail geometry snapping.")
    parser.add_argument("--refresh-belgium", action="store_true")
    parser.add_argument("--snap", nargs=2, metavar=("LAT", "LON"))
    args = parser.parse_args()

    snapper = get_rail_snapper()
    if args.refresh_belgium:
        print(json.dumps(snapper.refresh_belgium_cache(), indent=2))
    if args.snap:
        print(json.dumps(snapper.snap(float(args.snap[0]), float(args.snap[1])), indent=2))
