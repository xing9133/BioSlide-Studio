"""Inspect a slide and optionally read a bounded ROI."""
import argparse
import json
from dataclasses import asdict
from .reader import Region
from .open_slide import open_slide,select_backend


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("path")
    p.add_argument("--backend",choices=["auto","tiff","tiled-tiff","bioformats","openslide"],default="auto")
    p.add_argument("--jar")
    p.add_argument("--series",type=int)
    p.add_argument("--z",type=int)
    p.add_argument("--t",type=int)
    p.add_argument("--roi",type=int,nargs=5,metavar=("LEVEL","X","Y","W","H"))
    p.add_argument("--list-series",action="store_true")
    a=p.parse_args()
    backend=select_backend(a.path) if a.backend=="auto" else a.backend
    if a.list_series:
        if backend=="bioformats":
            if not a.jar:
                p.error("--list-series requires --jar for Bio-Formats")
            from .bioformats_reader import list_series
            rows=list_series(a.path,jar=a.jar)
        elif backend in ("tiff","tiled-tiff"):
            import tifffile
            with tifffile.TiffFile(a.path) as tif:
                rows=[{"series":i,"name":s.name,"axes":s.axes,"shape":s.shape,
                       "levels":len(s.levels)} for i,s in enumerate(tif.series)]
        else:
            p.error("series listing not supported for this backend")
        print(json.dumps(rows,indent=2,ensure_ascii=False))
        return
    with open_slide(a.path,backend=backend,jar=a.jar,series=a.series,z=a.z,t=a.t) as r:
        data=asdict(r.info)
        data["backend"]=backend
        if backend=="bioformats":
            data.update(backend_version=r.backend_version,series_count=r.series_count,size_z=r.size_z,size_t=r.size_t,used_files=r.used_files)
        if backend=="openslide":
            data.update(backend_version=r.backend_version,pixel_semantics=r.pixel_semantics,objective_power=r.objective_power)
        if a.roi:
            pixels=r.read_region(Region(*a.roi))
            data["roi"]={"shape":list(pixels.shape),"dtype":str(pixels.dtype)}
        print(json.dumps(data,indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
