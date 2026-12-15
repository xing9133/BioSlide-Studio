"""Explicit local, read-only MRXS acceptance smoke. No network, no SSI writes."""
import argparse,json
from pathlib import Path
import numpy as np
import openslide
from bioslide.open_slide import open_slide
from bioslide.reader import Region
from bioslide.mrxs_bundle import fingerprint
from bioslide.roi_archive import source_signature

def validate(path):
    path=Path(path).resolve()
    before=fingerprint(path)
    main=path.stat()
    results=[]
    with open_slide(path) as reader,openslide.OpenSlide(str(path)) as oracle:
        sig=source_signature(path,reader)
        if oracle.properties.get(openslide.PROPERTY_NAME_VENDOR)!="mirax":
            raise ValueError("OpenSlide did not identify the MIRAX backend")
        assert len(reader.info.levels)==oracle.level_count
        for i,lv in enumerate(reader.info.levels):
            assert (lv.width,lv.height)==oracle.level_dimensions[i]
            w,h=min(128,lv.width),min(128,lv.height)
            for fx,fy in ((0,0),(.5,.5),(1,1)):
                x,y=round((lv.width-w)*fx),round((lv.height-h)*fy)
                box=Region(i,x,y,w,h)
                actual=reader.read_region(box)
                expected=np.asarray(oracle.read_region((round(x*lv.downsample_x),round(y*lv.downsample_y)),i,(w,h))).transpose(2,0,1)
                np.testing.assert_array_equal(actual,expected)
            results.append({"level":i,"size":[lv.width,lv.height],"samples":3,"rgba_equal":True})
        assert source_signature(path,reader)==sig
        report={"scope":"read-only decoder/coordinate smoke against same OpenSlide library; not independent vendor software validation",
                "pixel_semantics":reader.pixel_semantics,"vendor":reader.info.source_format,
                "pixel_size_xy_um":[reader.info.pixel_size_x_um,reader.info.pixel_size_y_um],
                "levels":results,"backend_version":reader.backend_version}
    assert fingerprint(path)==before
    now=path.stat()
    assert (main.st_size,main.st_mtime_ns)==(now.st_size,now.st_mtime_ns)
    report["bundle_metadata_unchanged"]=True
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("slide",type=Path)
    args=parser.parse_args()
    print(json.dumps(validate(args.slide),ensure_ascii=False,indent=2,allow_nan=False))
