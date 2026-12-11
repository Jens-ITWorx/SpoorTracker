from __future__ import annotations

"""Canonical SpoorTracker API schemas and examples.
These are descriptive schemas meant for docs, frontend integration, and regression checks.
"""

from copy import deepcopy

META_SCHEMA = {
    "type": "object",
    "description": "Uniforme response envelope voor frontend-gerichte endpoints.",
    "required": ["timestamp", "count", "filters"],
    "properties": {
        "timestamp": {"type": "string", "format": "date-time", "description": "UTC timestamp van de response."},
        "count": {"type": "integer", "description": "Aantal records in data."},
        "filters": {"type": "object", "description": "Effectief toegepaste filters of queryparameters."},
        "entity": {"type": "string", "description": "Hoofdentity van deze response."},
        "includes": {"type": "array", "items": {"type": "string"}, "description": "Opgenomen subblokken in de response."},
    },
}

TRAIN_SCHEMA = {
    "type": "object",
    "description": "Canonieke treinrepresentatie voor map, board en route-segmenten.",
    "required": ["id", "shortname", "type", "lat", "lon"],
    "properties": {
        "id": {"type": "string", "description": "Unieke voertuig/service identifier."},
        "shortname": {"type": "string", "description": "Publieke treinaanduiding, bv. IC 1832."},
        "train_number": {"type": "string", "description": "Treinnummer zonder typeprefix indien beschikbaar."},
        "type": {"type": "string", "enum": ["IC", "L", "S", "P", "INT"], "description": "Genormaliseerd treintype."},
        "lat": {"type": "number", "description": "Laatste gekende latitude."},
        "lon": {"type": "number", "description": "Laatste gekende longitude."},
        "status": {"type": "string", "enum": ["scheduled", "running", "moving", "at_station", "arrived"], "description": "Genormaliseerde live status."},
        "delay": {"type": "integer", "description": "Huidige vertraging in seconden."},
        "delay_bucket": {"type": "string", "enum": ["on_time", "minor_delay", "major_delay", "severe_delay"], "description": "Backend bucket voor vertraging."},
        "origin": {"type": "string", "description": "Startstation, indien gekend."},
        "destination": {"type": "string", "description": "Bestemming of rijrichting."},
        "current_station": {"type": "string", "description": "Huidige of laatste stop."},
        "next_station": {"type": "string", "description": "Volgende gekende stop."},
        "platform": {"type": "string", "description": "Actueel of geplande spoorinfo."},
        "active": {"type": "boolean", "description": "Of de backend de trein als actief beschouwt."},
        "is_favorite": {"type": "boolean", "description": "Persoonlijke favoriet voor huidige gebruiker."},
        "confidence_score": {"type": "number", "description": "Backend confidence-score voor livepositie / routecontext."},
        "first_seen": {"type": "string", "format": "date-time"},
        "last_seen": {"type": "string", "format": "date-time"},
    },
}

STATION_PAGE_SCHEMA = {
    "type": "object",
    "description": "Frontend-klare stationspagina payload.",
    "required": ["station", "boards", "raw"],
    "properties": {
        "station": {
            "type": "object",
            "required": ["name", "summary", "traffic", "intelligence"],
            "properties": {
                "id": {"type": "string"},
                "name": {"type": "string"},
                "lat": {"type": "number"},
                "lon": {"type": "number"},
                "reliability_score": {"type": ["integer", "null"]},
                "summary": {"type": "object"},
                "traffic": {"type": "object"},
                "intelligence": {"type": "object"},
                "facilities": {"type": "object"},
                "alerts": {"type": "array", "items": {"type": "object"}},
                "compositions": {"type": "array", "items": {"type": "object"}},
            },
        },
        "boards": {
            "type": "object",
            "properties": {
                "departures": {"type": "array", "items": {"type": "object"}},
                "arrivals": {"type": "array", "items": {"type": "object"}},
            },
        },
        "raw": {"type": "object", "description": "Originele backend payload voor debugging."},
    },
}

VEHICLE_PAGE_SCHEMA = {
    "type": "object",
    "description": "Frontend-klare voertuigpagina payload.",
    "required": ["vehicle", "route", "history", "raw"],
    "properties": {
        "vehicle": {
            "type": "object",
            "required": ["id", "service_id", "live"],
            "properties": {
                "id": {"type": "string"},
                "service_id": {"type": "string"},
                "trip_date": {"type": ["string", "null"]},
                "train_type": {"type": ["string", "null"]},
                "direction": {"type": ["string", "null"]},
                "live": {"type": "object"},
                "composition": {"type": "object"},
                "propagation": {"type": "object"},
            },
        },
        "route": {
            "type": "object",
            "properties": {
                "stops": {"type": "array", "items": {"type": "object"}},
                "stop_count": {"type": "integer"},
                "alerts": {"type": "array", "items": {"type": "object"}},
            },
        },
        "history": {"type": "object"},
        "raw": {"type": "object"},
    },
}

JOURNEY_SCHEMA = {
    "type": "object",
    "description": "Canonieke journey/connection voor planner en personal history.",
    "required": ["from", "to"],
    "properties": {
        "id": {"type": "string"},
        "from": {"type": "string"},
        "to": {"type": "string"},
        "departure": {"type": ["string", "null"], "description": "Vertrektijd of ISO timestamp."},
        "arrival": {"type": ["string", "null"], "description": "Aankomsttijd of ISO timestamp."},
        "duration_min": {"type": ["integer", "null"]},
        "delay_min": {"type": ["integer", "null"]},
        "transfers": {"type": ["integer", "null"]},
        "reliability_score": {"type": ["integer", "null"]},
        "reliability_badge": {"type": ["object", "null"]},
        "prediction": {"type": ["object", "null"]},
        "segments": {"type": "array", "items": {"type": "object"}},
    },
}


REFERENCE_MANIFEST_SCHEMA = {
    'type': 'object',
    'description': 'Volledige backend referentiepayload voor tooling en frontend-AI.',
    'properties': {
        'generated_at': {'type': 'string', 'format': 'date-time'},
        'routes': {'type': 'array', 'items': {'type': 'object'}},
        'databases': {'type': 'array', 'items': {'type': 'object'}},
        'schemas': {'type': 'object'},
        'examples': {'type': 'object'},
        'project_files': {'type': 'array', 'items': {'type': 'string'}},
        'relationships': {'type': 'array', 'items': {'type': 'object'}},
    },
}

SCHEMAS = {
    "meta": META_SCHEMA,
    "train": TRAIN_SCHEMA,
    "station_page": STATION_PAGE_SCHEMA,
    "vehicle_page": VEHICLE_PAGE_SCHEMA,
    "journey": JOURNEY_SCHEMA,
    "reference_manifest": REFERENCE_MANIFEST_SCHEMA,
}

EXAMPLES = {
    "train": {
        "id": "BE.NMBS.IC1832",
        "shortname": "IC 1832",
        "train_number": "1832",
        "type": "IC",
        "lat": 51.028,
        "lon": 4.478,
        "status": "running",
        "delay": 180,
        "delay_bucket": "minor_delay",
        "origin": "Brussel-Centraal",
        "destination": "Antwerpen-Centraal",
        "current_station": "Mechelen",
        "next_station": "Antwerpen-Berchem",
        "platform": "5",
        "active": True,
        "is_favorite": False,
        "confidence_score": 0.87,
        "first_seen": "2026-04-18T08:10:00+00:00",
        "last_seen": "2026-04-18T08:32:00+00:00",
    },
    "station_page": {
        "station": {
            "id": "BE.NMBS.008821006",
            "name": "Brussel-Centraal",
            "lat": 50.8458,
            "lon": 4.3572,
            "reliability_score": 84,
            "summary": {"total_services": 214, "avg_arrival_delay_min": 2.9, "pct_on_time": 81},
            "traffic": {"departures_live": 24, "arrivals_live": 19, "busy_hours": [7, 8, 17]},
            "intelligence": {"platform_patterns": [], "trending_routes": []},
            "facilities": {"ticket_machine": True, "wifi": True},
            "alerts": [],
            "compositions": [],
        },
        "boards": {"departures": [], "arrivals": []},
        "raw": {"station": "Brussel-Centraal"},
    },
    "vehicle_page": {
        "vehicle": {
            "id": "BE.NMBS.IC1832",
            "service_id": "IC 1832",
            "trip_date": "2026-04-18",
            "train_type": "IC",
            "direction": "Antwerpen-Centraal",
            "live": {"current_stop": "Mechelen", "next_stop": "Antwerpen-Berchem", "current_delay_min": 3, "status": "running"},
            "composition": {},
            "propagation": {"predicted_final_delay_min": 4},
        },
        "route": {"stops": [], "stop_count": 12, "alerts": []},
        "history": {"summary": {"total": 42, "pct_on_time": 78}},
        "raw": {},
    },
    "journey": {
        "id": "journey:brussel-centraal:antwerpen-centraal:2026-04-18T08:30",
        "from": "Brussel-Centraal",
        "to": "Antwerpen-Centraal",
        "departure": "08:30",
        "arrival": "09:11",
        "duration_min": 41,
        "delay_min": 3,
        "transfers": 0,
        "reliability_score": 88,
        "reliability_badge": {"label": "Sterk", "color": "#3caf69"},
        "prediction": {"sample_size": 28, "predicted_delay_min": 2.5, "confidence": "medium"},
        "segments": [{"from": "Brussel-Centraal", "to": "Antwerpen-Centraal", "train": deepcopy(TRAIN_SCHEMA)}],
    },
}

ENDPOINT_EXAMPLES = {
    "/api/map/live": {
        "request": {"method": "GET", "query": {"limit": 100}},
        "response": {"timestamp": "2026-04-18T08:32:00+00:00", "count": 1, "trains": [EXAMPLES["train"]]},
    },
    "/api/board/national": {
        "request": {"method": "GET", "query": {"limit": 50, "sort_by": "delay_desc"}},
        "response": {"timestamp": "2026-04-18T08:32:00+00:00", "count": 1, "kpis": {"active_trains": 1}, "trains": [EXAMPLES["train"]], "highlights": {"top_delays": []}},
    },
    "/api/planner/advanced": {
        "request": {"method": "GET", "query": {"from": "Brussel-Centraal", "to": "Antwerpen-Centraal", "sort_by": "reliable"}},
        "response": {"meta": {"timestamp": "2026-04-18T08:32:00+00:00", "count": 1, "filters": {"from": "Brussel-Centraal", "to": "Antwerpen-Centraal"}, "entity": "journey", "includes": ["prediction", "segments"]}, "data": [EXAMPLES["journey"]]},
    },
    "/api/stations/page": {
        "request": {"method": "GET", "query": {"name": "Brussel-Centraal"}},
        "response": {"meta": {"timestamp": "2026-04-18T08:32:00+00:00", "count": 1, "filters": {"name": "Brussel-Centraal"}, "entity": "station_page"}, "data": EXAMPLES["station_page"]},
    },
    "/api/vehicle/page": {
        "request": {"method": "GET", "query": {"id": "IC 1832"}},
        "response": {"meta": {"timestamp": "2026-04-18T08:32:00+00:00", "count": 1, "filters": {"id": "IC 1832"}, "entity": "vehicle_page"}, "data": EXAMPLES["vehicle_page"]},
    },
}


def get_schema_payload() -> dict:
    return deepcopy(SCHEMAS)


def get_examples_payload() -> dict:
    return deepcopy({"entities": EXAMPLES, "endpoints": ENDPOINT_EXAMPLES})
