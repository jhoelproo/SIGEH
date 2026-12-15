"""Rolling per-process timings, without arguments, results or patient identifiers."""

from collections import deque
from functools import wraps
from math import ceil, isfinite
from threading import Lock
from time import perf_counter

TARGETS = {
    "login": 3000,
    "history": 1000,
    "validation": 2000,
    "receipt": 3000,
    "pdf": 2000,
    "shift": 5000,
    "database": 1000,
}
SAMPLES = 64


class Measurements:
    def __init__(self) -> None:
        self._lock = Lock()
        self._samples: dict[str, deque[int]] = {
            key: deque(maxlen=SAMPLES) for key in TARGETS
        }

    def record(self, name: str, ms: float) -> None:
        if name not in TARGETS or not isfinite(ms) or ms < 0:
            raise ValueError("Medición inválida")
        with self._lock:
            self._samples[name].append(round(ms))

    def snapshot(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {
                key: {
                    "samples": len(values),
                    "p95": sorted(values)[ceil(len(values) * 0.95) - 1],
                }
                for key, values in self._samples.items()
                if values
            }


measurements = Measurements()


def timed(name: str):
    def decorate(fn):
        @wraps(fn)
        def measure(*args, **kwargs):
            start = perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                measurements.record(name, (perf_counter() - start) * 1000)

        return measure

    return decorate
