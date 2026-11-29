"""Deterministic routing from explicit, measured or operator-supplied inventory."""
from dataclasses import dataclass
from math import isfinite
from .adapters import PROVIDERS


@dataclass(frozen=True)
class Candidate:
    provider: str
    model: str
    capabilities: list
    available: bool
    quota_remaining: int
    latency_ms: float
    quality: float

    def __post_init__(self):
        if self.provider not in PROVIDERS or not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("Unknown provider or blank model")
        if (type(self.available) is not bool or type(self.quota_remaining) is not int
                or self.quota_remaining < 0 or not isinstance(self.capabilities, list)
                or not all(isinstance(x, str) for x in self.capabilities)):
            raise ValueError("Invalid availability, quota or capabilities")
        if (type(self.latency_ms) not in (int, float) or not isfinite(self.latency_ms)
                or self.latency_ms <= 0 or type(self.quality) not in (int, float)
                or not isfinite(self.quality) or not 0 <= self.quality <= 1):
            raise ValueError("Invalid latency or quality")


def route(inventory, kind, prefer="quality", exclude=()):
    if prefer not in {"quality", "speed"} or not kind:
        raise ValueError("Specify a task kind and quality/speed preference")
    rows = [Candidate(**item) for item in inventory]
    eligible = [c for c in rows if c.available and c.quota_remaining > 0
                and kind in c.capabilities and c.provider not in exclude]
    if not eligible:
        raise ValueError("No verified eligible candidate; refresh inventory or select manually")
    def key(c):
        ranking = (-c.quality, c.latency_ms) if prefer == "quality" else (c.latency_ms, -c.quality)
        return (*ranking, -c.quota_remaining, c.provider, c.model)
    selected = min(eligible, key=key)
    return {"provider": selected.provider, "model": selected.model, "task_kind": kind,
            "quality": selected.quality, "latency_ms": selected.latency_ms,
            "quota_remaining": selected.quota_remaining, "preference": prefer,
            "source": "operator inventory; not live provider quota"}
