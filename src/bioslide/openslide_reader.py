"""OpenSlide decoded RGBA backend for WSI viewing, NOT native fluorescence."""
from math import isfinite
from pathlib import Path
import numpy as np
from .reader import SlideReader, SlideInfo, Level, ReaderError, RegionTooLarge


def _positive(value):
    try:
        result = float(value)
    except (ValueError, TypeError):
        return None
    return result if isfinite(result) and result > 0 else None


class OpenSlideReader(SlideReader):
    pixel_semantics = "decoded-rgba8-not-native-microscopy"

    def __init__(self, path, **kwargs):
        try:
            import openslide
        except ImportError as exc:
            raise ReaderError("Install optional openslide-python and openslide-bin") from exc
        self.path = Path(path)
        if self.path.suffix.lower()=='.mrxs':
            from .mrxs_bundle import fingerprint
            self.opening_bundle=fingerprint(self.path)
        self._slide = openslide.OpenSlide(str(self.path))
        s = self._slide
        try:
            self.backend_version = openslide.__library_version__
            self.objective_power = _positive(s.properties.get(openslide.PROPERTY_NAME_OBJECTIVE_POWER))
            self.icc_profile = getattr(s, "color_profile", None)
            self._downsamples = tuple(float(d) for d in s.level_downsamples)
            levels = tuple(Level(int(w), int(h), d, d)
                           for (w,h),d in zip(s.level_dimensions,self._downsamples,strict=True))
            super().__init__(SlideInfo(levels, ("Red","Green","Blue","Alpha"), "uint8",
                _positive(s.properties.get(openslide.PROPERTY_NAME_MPP_X)),
                _positive(s.properties.get(openslide.PROPERTY_NAME_MPP_Y)),
                str(s.properties.get(openslide.PROPERTY_NAME_VENDOR,"OpenSlide"))), **kwargs)
            if hasattr(s,"set_cache") and hasattr(openslide,"OpenSlideCache"):
                s.set_cache(openslide.OpenSlideCache(32*1024**2))
        except BaseException:
            s.close()
            raise

    def _read_region(self, region, channels):
        if region.width * region.height * 4 > self.max_region_bytes:
            raise RegionTooLarge("decoded RGBA exceeds region budget")
        d = self._downsamples[region.level]
        # OpenSlide uses level-zero coordinates; fractional level grids require rounding.
        x0, y0 = round(region.x*d), round(region.y*d)
        image = self._slide.read_region((x0,y0),region.level,(region.width,region.height))
        rgba = np.asarray(image)
        if rgba.shape != (region.height,region.width,4):
            raise ReaderError("unexpected OpenSlide RGBA shape")
        return np.ascontiguousarray(rgba[:,:,list(channels)].transpose(2,0,1))

    def _close(self):
        self._slide.close()
