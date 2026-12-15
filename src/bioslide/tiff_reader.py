"""First TIFF adapter: uncompressed memory-mappable single-series YX/CYX/YXS.

Compressed/tiled TIFFs and multidimensional OME layouts deliberately fail closed.
No fallback to full-frame decoding. Physical calibration is not yet parsed.
"""
from pathlib import Path
import numpy as np
import tifffile
from .reader import SlideReader, SlideInfo, Level, UnsupportedLayout


class MappedTiffReader(SlideReader):
    def __init__(self, path, **kwargs):
        self.path = Path(path)
        self._maps = []
        try:
            with tifffile.TiffFile(self.path) as tif:
                if len(tif.series) != 1:
                    raise UnsupportedLayout("selecting multiple series is not implemented")
                series = tif.series[0]
                axes = series.axes
                if axes not in ("YX", "CYX", "YXS"):
                    raise UnsupportedLayout(f"unsupported TIFF axes: {axes}")
                levels = []
                names = None
                dtype = None
                base_w = base_h = None
                for i, level in enumerate(series.levels):
                    if level.axes != axes:
                        raise UnsupportedLayout("inconsistent pyramid axes")
                    shape = level.shape
                    w, h = shape[axes.index("X")], shape[axes.index("Y")]
                    count = 1 if axes == "YX" else shape[axes.index("C" if axes == "CYX" else "S")]
                    if i == 0:
                        base_w, base_h = w, h
                        names = tuple(f"channel-{c+1}" for c in range(count))
                        dtype = np.dtype(level.dtype)
                    elif count != len(names) or np.dtype(level.dtype) != dtype:
                        raise UnsupportedLayout("inconsistent pyramid channel count or dtype")
                    levels.append(Level(w, h, base_w / w, base_h / h))
                    try:
                        mapped = tifffile.memmap(self.path, series=0, level=i, mode="r")
                    except (ValueError, OSError) as exc:
                        raise UnsupportedLayout("TIFF is not directly memory-mappable; tiled backend pending") from exc
                    if mapped.shape != shape:
                        mapped._mmap.close()
                        raise UnsupportedLayout("mapped TIFF shape mismatch")
                    self._maps.append(mapped)
            self._axes = axes
            super().__init__(SlideInfo(tuple(levels), names, dtype.str,
                                       source_format="TIFF"), **kwargs)
        except BaseException:
            self._close()
            raise

    def _read_region(self, region, channels):
        mapped = self._maps[region.level]
        ys = slice(region.y, region.y + region.height)
        xs = slice(region.x, region.x + region.width)
        out = np.empty((len(channels), region.height, region.width), dtype=np.dtype(self.info.dtype))
        for i, c in enumerate(channels):
            if self._axes == "YX":
                out[i] = mapped[ys, xs]
            elif self._axes == "CYX":
                out[i] = mapped[c, ys, xs]
            else:
                out[i] = mapped[ys, xs, c]
        return out

    def _close(self):
        for mapped in self._maps:
            mapped._mmap.close()
        self._maps.clear()
