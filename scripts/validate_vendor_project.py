"""Read-only local acceptance of an explicit multi-file Bio-Formats project."""
import argparse,json
from pathlib import Path
import numpy as np
from bioslide.bioformats_reader import list_series,BioFormatsReader
from bioslide.roi_archive import source_signature
from bioslide.reader import Region
def validate(path,jar):
    scenes=list_series(path,jar=jar)
    if not scenes:raise ValueError("no scenes")
    report=[]
    for s in scenes:
        with BioFormatsReader(path,jar=jar,series=s["series"],z=0,t=0) as r:
            before=source_signature(path,r)
            levels=[]
            for i,lv in enumerate(r.info.levels):
                w,h=min(lv.width,128),min(lv.height,128)
                x,y=(lv.width-w)//2,(lv.height-h)//2
                a=r.read_region(Region(i,x,y,w,h))
                np.testing.assert_array_equal(a,r.read_region(Region(i,x,y,w,h)))
                if w>1:np.testing.assert_array_equal(a[:,:,:w//2],r.read_region(Region(i,x,y,w//2,h)))
                levels.append({"level":i,"size":[lv.width,lv.height],"dtype":str(a.dtype),"nonconstant":bool(np.std(a)>0)})
            assert source_signature(path,r)==before
            report.append({"series":s["series"],"levels":levels,"channels":len(r.info.channels),
                           "size_z":r.size_z,"size_t":r.size_t,"pixel_size_xy_um":[r.info.pixel_size_x_um,r.info.pixel_size_y_um],
                           "used_file_count":len(r.used_files),"backend_version":r.backend_version})
    return {"scope":"decoder repeatability and region consistency, not independent stitching or calibration validation","scenes":report}
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("project",type=Path);p.add_argument("--jar",required=True,type=Path)
    a=p.parse_args();print(json.dumps(validate(a.project,a.jar),indent=2,allow_nan=False))
