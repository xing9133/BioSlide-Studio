import json
import threading
from dataclasses import replace
import numpy as np
import pytest
import tifffile
from PIL import Image
from bioslide.reader import SyntheticReader,SlideReader,SlideInfo,Level,Region
from bioslide.roi import fixed_roi
from bioslide.analysis_bridge import prepare_handoff,verify_handoff

@pytest.mark.parametrize("engine",["quant-pro","adaptive-lab"])
def test_native_handoff(tmp_path,engine):
    p=tmp_path/"source.tif"
    p.write_bytes(b"synthetic")
    with SyntheticReader(width=200,height=200) as r:
        roi=replace(fixed_roi(100,100,40,30,0,"pixels",r.info),group="Control",label="CA1",note="中文")
        target=tmp_path/engine
        m=prepare_handoff(r,[roi],target,source=p,engine=engine,mode="native-yx",aliases=["DAPI","IBA1"])
        assert m["engine"]==engine and not m["analysis_performed"] and not m["display_adjustment_applied"]
        assert m["fields"][0]["biological_replicate"] is None
        assert verify_handoff(target)==json.loads((target/"handoff.json").read_text(encoding="utf-8"))
        f=target/m["fields"][0]["files"][0]["path"]
        np.testing.assert_array_equal(tifffile.imread(f),r.read_region(Region(0,80,85,40,30),[0])[0])
        f.write_bytes(b"tamper")
        with pytest.raises(ValueError):
            verify_handoff(target)
        assert p.read_bytes()==b"synthetic"

def test_reject_rotate_history_and_unknown_target(tmp_path):
    p=tmp_path/"source.tif"
    p.write_bytes(b"source")
    with SyntheticReader(width=200,height=200) as r:
        a=fixed_roi(100,100,40,40,0,"pixels",r.info)
        b=fixed_roi(100,100,40,40,20,"pixels",r.info)
        for roi,engine,mode in ((b,"quant-pro","native-yx"),(replace(a,legacy_source="old"),"adaptive-lab","native-yx"),(a,"auto","native-yx"),(a,"adaptive-lab","decoded-rgb8")):
            with pytest.raises(ValueError):
                prepare_handoff(r,[roi],tmp_path/"bad",source=p,engine=engine,mode=mode)
        cancel=threading.Event()
        with pytest.raises(RuntimeError):
            prepare_handoff(r,[a],tmp_path/"cancel",source=p,engine="quant-pro",mode="native-yx",cancel=cancel,progress=lambda i,n:cancel.set())
        assert not (tmp_path/"cancel").exists()

class RGBReader(SlideReader):
    pixel_semantics="decoded-rgba8-not-native-microscopy"
    def __init__(self,transparent=False):
        super().__init__(SlideInfo((Level(100,100),),("Red","Green","Blue","Alpha"),"uint8"))
        self.transparent=transparent
    def _read_region(self,r,channels):
        a=np.empty((4,r.height,r.width),np.uint8)
        for i,value in enumerate((20,110,200,0 if self.transparent else 255)):
            a[i]=value
        return a[list(channels)].copy()

def test_rgb_unmodified_and_transparency(tmp_path):
    p=tmp_path/"source.svs"
    p.write_bytes(b"test")
    with RGBReader() as r:
        roi=fixed_roi(50,50,40,40,0,"pixels",r.info)
        target=tmp_path/"rgb"
        m=prepare_handoff(r,[roi],target,source=p,engine="adaptive-lab",mode="decoded-rgb8")
        a=np.asarray(Image.open(target/m["fields"][0]["files"][0]["path"]))
        assert a.shape==(40,40,3) and np.all(a==[20,110,200])
        with pytest.raises(ValueError):
            prepare_handoff(r,[roi],tmp_path/"native",source=p,engine="quant-pro",mode="native-yx")
    with RGBReader(True) as r:
        with pytest.raises(ValueError,match="透明"):
            prepare_handoff(r,[roi],tmp_path/"transparent",source=p,engine="adaptive-lab",mode="decoded-rgb8")
        assert not (tmp_path/"transparent").exists()
