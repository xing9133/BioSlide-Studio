"""Strict, bounded native-pixel region interface.

Coordinates are in the selected level, not in display or level-0 pixels.
No implicit clipping, scene selection, projection, resampling or RGB conversion.
Readers are context managed and currently intended for single-thread ownership.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from math import isfinite
from operator import index
import numpy as np


class ReaderError(RuntimeError):
    pass


class UnsupportedLayout(ReaderError):
    pass


class RegionTooLarge(ReaderError):
    pass


@dataclass(frozen=True)
class Level:
    width: int
    height: int
    downsample_x: float = 1.0
    downsample_y: float = 1.0


@dataclass(frozen=True)
class SlideInfo:
    levels: tuple[Level, ...]
    channels: tuple[str, ...]
    dtype: str
    pixel_size_x_um: float | None = None
    pixel_size_y_um: float | None = None
    source_format: str = "unknown"

    def __post_init__(self):
        if not self.levels or not self.channels:
            raise ValueError("levels and channels must be nonempty")
        for level in self.levels:
            if level.width <= 0 or level.height <= 0:
                raise ValueError("invalid level dimensions")
            if any(not isfinite(d) or d <= 0 for d in
                   (level.downsample_x, level.downsample_y)):
                raise ValueError("invalid downsample")
        for size in (self.pixel_size_x_um, self.pixel_size_y_um):
            if size is not None and (not isfinite(size) or size <= 0):
                raise ValueError("invalid physical pixel size")
        if np.dtype(self.dtype).kind not in "uif":
            raise ValueError("unsupported native numeric dtype")


@dataclass(frozen=True)
class Region:
    level: int
    x: int
    y: int
    width: int
    height: int


def _integer(value):
    if isinstance(value, (bool, np.bool_)):
        raise TypeError("expected integer, not bool")
    return index(value)


class SlideReader(ABC):
    def __init__(self, info: SlideInfo, *, max_region_bytes: int = 64 * 1024**2):
        self.info = info
        self.max_region_bytes = _integer(max_region_bytes)
        if self.max_region_bytes <= 0:
            raise ValueError("max_region_bytes must be positive")
        self._closed = False

    def __enter__(self):
        if self._closed:
            raise ReaderError("reader closed")
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if not self._closed:
            self._closed = True
            self._close()

    def _close(self):
        pass

    def read_region(self, region: Region, channels=None) -> np.ndarray:
        if self._closed:
            raise ReaderError("reader closed")
        r = Region(*(_integer(v) for v in
                     (region.level, region.x, region.y, region.width, region.height)))
        if not 0 <= r.level < len(self.info.levels):
            raise ValueError("invalid level")
        level = self.info.levels[r.level]
        if (min(r.x, r.y) < 0 or min(r.width, r.height) <= 0
                or r.x + r.width > level.width or r.y + r.height > level.height):
            raise ValueError("region outside level")
        selected = tuple(range(len(self.info.channels))) if channels is None else tuple(
            _integer(c) for c in channels)
        if not selected or len(set(selected)) != len(selected) or any(
                c < 0 or c >= len(self.info.channels) for c in selected):
            raise ValueError("invalid or duplicate channel selection")
        dtype = np.dtype(self.info.dtype)
        required = r.width * r.height * len(selected) * dtype.itemsize
        if required > self.max_region_bytes:
            raise RegionTooLarge(f"requested {required} bytes; limit {self.max_region_bytes}")
        array = self._read_region(r, selected)
        if array.shape != (len(selected), r.height, r.width) or array.dtype != dtype:
            raise ReaderError("backend returned wrong shape or dtype")
        return array

    @abstractmethod
    def _read_region(self, region: Region, channels: tuple[int, ...]) -> np.ndarray:
        """Return an independent native CYX array."""


class SyntheticReader(SlideReader):
    """Procedural test image, no full-slide allocation; not biological data."""

    def __init__(self, width=100_000, height=80_000, **kwargs):
        info = SlideInfo((Level(width, height), Level((width+3)//4, (height+3)//4, 4, 4)),
                         ("synthetic-0", "synthetic-1"), "uint16", 0.25, 0.25, "synthetic")
        super().__init__(info, **kwargs)

    def _read_region(self, region, channels):
        step = 1 if region.level == 0 else 4
        x = np.arange(region.x, region.x + region.width, dtype=np.uint64) * step
        y = np.arange(region.y, region.y + region.height, dtype=np.uint64) * step
        out = np.empty((len(channels), region.height, region.width), dtype=np.uint16)
        # Compute one row at a time to bound temporary memory.
        for i, c in enumerate(channels):
            for j, row in enumerate(y):
                out[i, j] = (x + row * 3 + c * 1009) % 65536
        return out
