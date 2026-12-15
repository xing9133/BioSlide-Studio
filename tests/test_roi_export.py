import json
import threading
import numpy as np
import pytest
import tifffile
from PIL import Image
from bioslide.reader import SyntheticReader,Region
from bioslide.roi import fixed_roi
from bioslide.roi_export import export_bundle,output_plane
from bioslide.fluorescence import default_styles

def test_exact_streaming_and_display(tmp_path):
    with SyntheticReader(width=1000,height=800) as r:
        roi=fixed_roi(400,400,301,277,0,"pixels",r.info)
        dest=tmp_path/"bundle"
        m=export_bundle(r,roi,dest,styles=default_styles(r.info.channels,r.info.dtype),bigtiff=True)
        expected=r.read_region(Region(0,250,262,301,277),[0])[0]
        with tifffile.TiffFile(dest/"raw_C01.tif") as f:
            assert f.is_bigtiff
            np.testing.assert_array_equal(f.asarray(),expected)
        assert Image.open(dest/"display_Merge.png").size==(301,277)
        assert m["resampling"]=="none"
        assert json.loads((dest/"manifest.json").read_text())["source_dtype"]=="uint16"
        with pytest.raises(FileExistsError):
            export_bundle(r,roi,dest)

def test_rotated_and_cancel(tmp_path):
    with SyntheticReader(width=100,height=100) as r:
        roi=fixed_roi(50,50,20,10,30,"pixels",r.info)
        a=output_plane(r,roi,0,0,0,20,10)
        assert a.shape==(10,20)
        assert a.dtype==np.uint16
        with pytest.raises(ValueError):
            export_bundle(r,roi,tmp_path/"bad")
        m=export_bundle(r,roi,tmp_path/"rot",native=False,display=True,fmt="jpeg")
        assert m["resampling"]=="nearest_neighbor_pixel_centers"
        assert not list((tmp_path/"rot").glob("raw*"))
        cancel=threading.Event()
        cancel.set()
        with pytest.raises(RuntimeError):
            export_bundle(r,roi,tmp_path/"cancel",native=False,cancel=cancel)
        assert not (tmp_path/"cancel").exists()
        assert not list(tmp_path.glob(".bioslide-*"))
