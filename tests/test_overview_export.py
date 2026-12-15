import json,base64,hashlib
from dataclasses import replace
import numpy as np
import pytest
from PIL import Image
from bioslide.reader import SyntheticReader,SlideInfo,Level
from bioslide.roi import fixed_roi
from bioslide.overview_export import export_overview,plan_overview,scale_spec

def test_overview_calibration_and_boxes(tmp_path):
    source=tmp_path/"fixture.tif";source.write_bytes(b"synthetic")
    with SyntheticReader(width=4000,height=3200) as r:
        a=fixed_roi(500,600,200,200,0,"pixels",r.info)
        b=fixed_roi(3000,2000,240,200,30,"pixels",r.info)
        out=tmp_path/"figure"
        m=export_overview(r,[a,b],out,source=source,max_side=500,overview_bar=100,detail_bar=10)
        assert m["level"]==1 and m["overview_source_pixels_per_output_xy"]==[8,8]
        ov,local,rot=m["items"]
        assert ov["scale_bar"]["um_per_output_pixel"]==2
        assert ov["scale_bar"]["drawn_pixels"]==50
        assert local["scale_bar"]["drawn_pixels"]==40
        np.testing.assert_allclose(ov["boxes"][0]["overview_corners"],np.asarray(a.corners())/8)
        assert rot["resampling"]=="nearest-neighbor"
        assert Image.open(out/ov["file"]).size==tuple(ov["output_size"])
        assert Image.open(out/"overview_clean.png").size==tuple(ov["output_size"])
        doc=json.loads((out/"assay-matrix.json").read_text(encoding="utf-8"))
        assert doc["cols"]==["Overview","Detail 1","Detail 2"] and not doc["settings"]["scaleOn"]
        for s,i in zip(doc["sources"],m["items"]):
            assert hashlib.sha256(base64.b64decode(s["data"].split(",")[1])).hexdigest()==i["sha256"]
        assert source.read_bytes()==b"synthetic"
        with pytest.raises(ValueError):export_overview(r,[a],tmp_path/"bad",source=source,max_side=500,overview_bar=10000)
        assert not (tmp_path/"bad").exists()

def test_missing_calibration_and_non_square():
    info=SlideInfo((Level(1000,800),Level(250,200,4,4)),("A",),"uint16",.25,.5)
    assert plan_overview(info,256)[:3]==(0,256,205)
    assert plan_overview(info,256)[3:]==pytest.approx((1000/256,800/205))
    assert scale_spec(200,None) is None
    with pytest.raises(ValueError):scale_spec(200,None,20)
    with pytest.raises(ValueError):plan_overview(SlideInfo((Level(50000,50000),),("A",),"uint16"),2000)
    with pytest.raises(ValueError):scale_spec(200,.25,1000)
