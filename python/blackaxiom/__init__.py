"""Embedded BlackAxiom sessions. All simulation work runs in Rust."""
from enum import Enum

from ._native import FEATURES, BlackAxiomError, Session, __version__

__all__ = ["Session", "Checkpoint", "BlackAxiomError", "UNKNOWN", "FEATURES", "__version__"]


class _Unknown(Enum):
    UNKNOWN = "unknown"

    def __bool__(self):
        raise TypeError("Compare unknown values by identity with blackaxiom.UNKNOWN")


UNKNOWN = _Unknown.UNKNOWN


class Checkpoint(dict):
    """Detached Host save block. Check completeness before persisting it."""

    def require_complete(self):
        if self["unsaved"]:
            raise ValueError(f"Missing checkpoint components: {self['unsaved']}")
        return self
