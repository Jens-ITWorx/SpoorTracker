"""Background jobs en lifespan-registratie voor SpoorTrack."""

from .startup_tasks import create_lifespan

__all__ = ["create_lifespan"]
