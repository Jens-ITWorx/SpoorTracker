"""Central router registry for the SpoorTrack API.

This module is the source of truth for which routers are intentionally active
in production, and which router modules currently exist but are not wired into
``app.main``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from fastapi import FastAPI

from ..routers.admin import router as admin_router
from ..routers.auth import router as auth_router
from ..routers.map import router as map_router
from ..routers.personal import router as personal_router
from ..routers.planner import router as planner_router
from ..routers.realtime import router as realtime_router
from ..routers.user import router as user_router
from ..routers.dashboard import router as dashboard_router
from ..routers.compat import router as compat_router
from ..routers.reference import router as reference_router
from ..routers.stations import router as stations_router
from ..routers.stats import router as stats_router
from ..routers.trains import router as trains_router
from ..routers.trips import router as trips_router


@dataclass(frozen=True)
class RouterRegistration:
    name: str
    router: object


@dataclass(frozen=True)
class InactiveRouterModule:
    name: str
    status: str
    reason: str


ACTIVE_ROUTERS: tuple[RouterRegistration, ...] = (
    RouterRegistration("auth", auth_router),
    RouterRegistration("stations", stations_router),
    RouterRegistration("trains", trains_router),
    RouterRegistration("stats", stats_router),
    RouterRegistration("planner", planner_router),
    RouterRegistration("trips", trips_router),
    RouterRegistration("personal", personal_router),
    RouterRegistration("admin", admin_router),
    RouterRegistration("map", map_router),
    RouterRegistration("realtime", realtime_router),
    RouterRegistration("user", user_router),
    RouterRegistration("dashboard", dashboard_router),
    RouterRegistration("compat", compat_router),
    RouterRegistration("reference", reference_router),
)

# These modules exist in app/routers but are not part of the production router
# set in app.main. Keep this inventory explicit so future work does not build on
# accidental or duplicate endpoint implementations.
INACTIVE_ROUTER_MODULES: tuple[InactiveRouterModule, ...] = (
    InactiveRouterModule(
        name="analytics",
        status="inactive",
        reason="Alternative analytics endpoints; not registered in main.py.",
    ),
    # compat router is now active
    # dashboard router is now active
    # user router is now active (activated for personal trip management)
)


def include_active_routers(app: FastAPI, routers: Iterable[RouterRegistration] = ACTIVE_ROUTERS) -> None:
    """Register the intentional production router set on the FastAPI app."""
    for registration in routers:
        app.include_router(registration.router)
