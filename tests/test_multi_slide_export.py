import json,threading
from dataclasses import replace
import numpy as np
import tifffile
import pytest
from PIL import Image
from bioslide.open_slide import open_slide
from bioslide.roi import fixed_roi
from bioslide.project_archive import capture
from bioslide.multi_slide_export import run_batch
from bioslide.display_recipe import make_recipe
from bioslide.fluorescence import ChannelStyle

class Point:
    def x(self):return 50.
    def y(self):return 50.

def test_independent_regions_and_styles(tmp_path):
    pytest.importorskip('zarr')
    jobs=[]
    for i,(cx,cy) in enumerate(((32,40),(80,64))):
        path=tmp_path/f"s{i}.tif"
        data=np.arange(128*128,dtype=np.uint16).reshape(128,128)+i*1000
        tifffile.imwrite(path,data,tile=(16,16))
        with open_slide(path) as reader:
            roi=replace(fixed_roi(cx,cy,20+i*4,24,0,"pixels",reader.info),group=f"G{i}")
            style=ChannelStyle(True,(255,0,0) if i==0 else (0,255,0),0,20000,1)
            entry=capture(path,reader,[roi],(Point(),1.,0.,(0,),False,False),1.,make_recipe(reader.info,"fluorescence",[style]))
            jobs.append(dict(entry=entry,uids=[roi.uid]))
    dst=tmp_path/"out"
    updates,summary=run_batch(jobs,dst,native=True,scale=False,labels=False)
    assert summary["roi_count"]==2 and summary["slide_count"]==2
    for i,row in enumerate(summary["records"]):
        folder=dst/row["folder"]
        batch=json.loads((folder/"batch_manifest.json").read_text(encoding="utf-8"))
        roi=jobs[i]["entry"]["archive"]["rois"][0]
        rf=folder/batch["records"][0]["folder"]
        data=tifffile.imread(jobs[i]["entry"]["path"])
        x=int(roi["cx"]-roi["width"]/2);y=int(roi["cy"]-roi["height"]/2)
        np.testing.assert_array_equal(tifffile.imread(rf/"raw_C01.tif"),data[y:y+roi["height"],x:x+roi["width"]])
        rgb=np.asarray(Image.open(rf/"display_Merge.png"))
        assert np.any(rgb[...,i]) and not np.any(rgb[...,1-i])
        assert updates[i]["after"]["rois"][0]["export_count"]==1
        assert updates[i]["before"]["rois"][0]["export_count"]==0
    cancel=threading.Event()
    with pytest.raises(RuntimeError):run_batch(jobs,tmp_path/"cancel",cancel=cancel,progress=lambda n,t:cancel.set())
    assert not (tmp_path/"cancel").exists()
    with pytest.raises(FileExistsError):run_batch(jobs,dst)
    p=tmp_path/"s1.tif";p.write_bytes(b"changed")
    with pytest.raises(Exception):run_batch(jobs,tmp_path/"bad")
    assert not (tmp_path/"bad").exists()
