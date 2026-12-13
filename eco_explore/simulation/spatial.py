"""Uniform-grid spatial hash for fast neighbour queries.

A naive "who is near me?" check compares every organism with every other one,
which is O(n^2). The spatial hash buckets organisms by grid cell so a query only
inspects the cells overlapping the search radius, giving roughly O(n) per tick.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Iterator, Protocol


class HasPosition(Protocol):
    x: float
    y: float


class SpatialHash:
    def __init__(self, cell_size: float) -> None:
        if cell_size <= 0:
            raise ValueError("cell_size must be positive")
        self.cell_size = cell_size
        self._buckets: dict[tuple[int, int], list] = defaultdict(list)

    def _key(self, x: float, y: float) -> tuple[int, int]:
        return (int(x // self.cell_size), int(y // self.cell_size))

    def rebuild(self, items: Iterable[HasPosition]) -> None:
        self._buckets.clear()
        for item in items:
            self._buckets[self._key(item.x, item.y)].append(item)

    def query(self, x: float, y: float, radius: float) -> Iterator:
        """Yield items within ``radius`` of (x, y)."""
        r2 = radius * radius
        cx0, cy0 = self._key(x - radius, y - radius)
        cx1, cy1 = self._key(x + radius, y + radius)
        for cx in range(cx0, cx1 + 1):
            for cy in range(cy0, cy1 + 1):
                bucket = self._buckets.get((cx, cy))
                if not bucket:
                    continue
                for item in bucket:
                    dx = item.x - x
                    dy = item.y - y
                    if dx * dx + dy * dy <= r2:
                        yield item
