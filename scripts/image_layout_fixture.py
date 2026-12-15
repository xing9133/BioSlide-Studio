from pathlib import Path
import sys
from dataclasses import replace
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.roi_export import export_batch
from bioslide.fluorescence import ChannelStyle
from bioslide.image_layout_bridge import list_bundles,build_project
root=Path(sys.argv[1]);root.mkdir()
with SyntheticReader(width=300,height=300) as r:
    rows=[replace(fixed_roi(80,80,80,80,0,"pixels",r.info),group="Control"),
          replace(fixed_roi(210,210,100,80,0,"pixels",r.info),group="Model")]
    styles=(ChannelStyle(True,(0,0,255),0,1000),ChannelStyle(True,(0,255,0),0,2000))
    export_batch(r,rows,root/"batch",source="synthetic.tif",native=False,styles=styles,aliases=["DAPI","IBA1"])
build_project(list_bundles(root/"batch"),root/"figure",mode="if",labels=["Control","Model"])

# Actual browser roundtrip for calibrated overview and independently scaled detail.
from bioslide.overview_export import export_overview
source=root/"overview-source.tif";source.write_bytes(b"synthetic fixture only")
with SyntheticReader(width=3200,height=2400) as r:
    rois=[replace(fixed_roi(800,600,200,200,0,"pixels",r.info),group="Control"),
          replace(fixed_roi(2300,1600,240,200,25,"pixels",r.info),group="Control")]
    export_overview(r,rois,root/"overview",source=source,styles=styles,max_side=800,overview_bar=100,detail_bar=10)

# Real licensed SVS: compare local crop to independent OpenSlide pixels,
# verify physical calibration and unchanged source hash before/after.
if len(sys.argv)>2:
    import openslide
    import numpy as np
    import hashlib,json
    from PIL import Image
    from bioslide.openslide_reader import OpenSlideReader
    from bioslide.roi import native_region
    svs=Path(sys.argv[2]).resolve()
    before=hashlib.sha256(svs.read_bytes()).hexdigest()
    with OpenSlideReader(svs) as r, openslide.OpenSlide(str(svs)) as oracle:
        assert abs(r.info.pixel_size_x_um-.499)<.002
        roi=replace(fixed_roi(864,1068,256,256,0,"pixels",r.info),group="Public SVS")
        result=export_overview(r,[roi],root/"real-svs",source=svs,channels=(0,1,2),
                               max_side=1200,overview_bar=200,detail_bar=25)
        ov,detail=result["items"]
        sx,sy=result["overview_source_pixels_per_output_xy"]
        assert np.allclose(ov["boxes"][0]["overview_corners"],np.asarray(roi.corners())/[sx,sy])
        assert abs(ov["scale_bar"]["ideal_pixels"]*sx*r.info.pixel_size_x_um-200)<1e-6
        assert abs(detail["scale_bar"]["ideal_pixels"]*r.info.pixel_size_x_um-25)<1e-6
        box=native_region(roi,r.info)
        expected=np.asarray(oracle.read_region((box.x,box.y),0,(box.width,box.height)))
        assert np.all(expected[...,3]==255)
        actual=np.asarray(Image.open(root/"real-svs"/detail["file"]))[:box.height,:box.width]
        np.testing.assert_array_equal(actual,expected[:,:,:3])
        assert np.any(actual!=255)
    assert hashlib.sha256(svs.read_bytes()).hexdigest()==before
    print(json.dumps({"scope":"public SVS display export and calibration, not clinical validation",
                      "source_unchanged":True,"overview_bar":ov["scale_bar"],"detail_bar":detail["scale_bar"]}))
