import os
import numpy as np
import pytest
import tifffile
from bioslide.reader import Region, RegionTooLarge
from bioslide.openslide_reader import OpenSlideReader


def test_generated_tiled_rgb(tmp_path):
    pytest.importorskip("openslide")
    path=tmp_path/"tiled.tif"
    a=np.arange(96*128*3,dtype=np.uint8).reshape(96,128,3)
    tifffile.imwrite(path,a,tile=(32,32),photometric="rgb")
    with OpenSlideReader(path) as r:
        assert r.pixel_semantics == "decoded-rgba8-not-native-microscopy"
        assert r.info.levels[0].width == 128
        out=r.read_region(Region(0,11,17,37,39))
        np.testing.assert_array_equal(out[:3],a[17:56,11:48].transpose(2,0,1))
        assert np.all(out[3]==255)
    with OpenSlideReader(path,max_region_bytes=100) as r:
        with pytest.raises(RegionTooLarge):
            r.read_region(Region(0,0,0,10,10),[0])


@pytest.mark.skipif(not os.environ.get("BIOSLIDE_SVS"), reason="real SVS fixture not configured")
def test_real_svs():
    import openslide
    path=os.environ["BIOSLIDE_SVS"]
    with OpenSlideReader(path) as r, openslide.OpenSlide(path) as oracle:
        assert r.info.levels[0].width == 2220
        assert r.info.levels[0].height == 2967
        assert r.info.pixel_size_x_um == pytest.approx(.499,abs=.002)
        box=Region(0,800,1000,129,137)
        data=r.read_region(box)
        expected=np.asarray(oracle.read_region((800,1000),0,(129,137))).transpose(2,0,1)
        np.testing.assert_array_equal(data,expected)
        assert np.any(data[:3]!=255)
        print("SVS",r.info,r.backend_version)
