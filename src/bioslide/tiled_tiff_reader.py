"""Read TIFF chunks through tifffile/Zarr, not full-frame decoding."""
from pathlib import Path
from math import prod
import numpy as np
import tifffile
from .metadata import ome_metadata, tiff_resolution, ome_objective
from .reader import SlideReader, SlideInfo, Level, UnsupportedLayout, RegionTooLarge


class TiledTiffReader(SlideReader):
    def __init__(self,path,*,series=0,max_chunk_bytes=16*1024**2,**kwargs):
        import zarr
        self._tif=tifffile.TiffFile(Path(path))
        self._stores=[]
        self._arrays=[]
        try:
            if not 0<=series<len(self._tif.series):
                raise ValueError("series out of range")
            self.series=series
            self._series_count=len(self._tif.series)
            s=self._tif.series[series]
            self._axes=s.axes
            if self._axes not in ("YX","CYX","YXS"):
                raise UnsupportedLayout(f"explicit multidimensional selection required: {self._axes}")
            levels=[]
            names=None
            dtype=None
            base_w=base_h=None
            for i,level in enumerate(s.levels):
                if level.axes!=self._axes:
                    raise UnsupportedLayout("inconsistent level axes")
                store=s.aszarr(level=i,maxworkers=1)
                self._stores.append(store)
                a=zarr.open(store,mode="r")
                if not isinstance(a,zarr.Array) or tuple(a.shape)!=tuple(level.shape):
                    raise UnsupportedLayout("unexpected Zarr layout")
                if prod(a.chunks)*np.dtype(a.dtype).itemsize>max_chunk_bytes:
                    raise RegionTooLarge("TIFF decoding chunk exceeds configured limit")
                w,h=a.shape[self._axes.index("X")],a.shape[self._axes.index("Y")]
                c=1 if self._axes=="YX" else a.shape[self._axes.index("C" if self._axes=="CYX" else "S")]
                if i==0:
                    base_w,base_h=w,h
                    dtype=np.dtype(a.dtype)
                    names=tuple(f"channel-{j+1}" for j in range(c))
                elif c!=len(names) or np.dtype(a.dtype)!=dtype:
                    raise UnsupportedLayout("inconsistent level dtype/channels")
                levels.append(Level(w,h,base_w/w,base_h/h))
                self._arrays.append(a)
            self.objective_power=ome_objective(self._tif.ome_metadata,series)
            px,py,ome_names=ome_metadata(self._tif.ome_metadata,series,len(names))
            # OME physical metadata takes precedence. Fall back only to explicit TIFF units.
            if not self._tif.ome_metadata:
                px,py=tiff_resolution(s.pages[0])
            super().__init__(SlideInfo(tuple(levels),ome_names or names,dtype.str,px,py,source_format="TIFF/Zarr"),**kwargs)
        except BaseException:
            self._close()
            raise

    def _read_region(self,region,channels):
        a=self._arrays[region.level]
        ys=slice(region.y,region.y+region.height)
        xs=slice(region.x,region.x+region.width)
        out=np.empty((len(channels),region.height,region.width),dtype=np.dtype(self.info.dtype))
        for i,c in enumerate(channels):
            if self._axes=="YX":
                out[i]=a[ys,xs]
            elif self._axes=="CYX":
                out[i]=a[c,ys,xs]
            else:
                out[i]=a[ys,xs,c]
        return out

    def _close(self):
        self._arrays.clear()
        try:
            for store in self._stores:
                store.close()
        finally:
            self._stores.clear()
            self._tif.close()
