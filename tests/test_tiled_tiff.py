import numpy as np
import pytest
import tifffile
from bioslide.reader import Region,RegionTooLarge,ReaderError
from bioslide.open_slide import select_backend,open_slide


@pytest.mark.parametrize("big",[True,False])
def test_compressed_pyramid(tmp_path,big):
    pytest.importorskip("zarr")
    path=tmp_path/"pyramid.tif"
    a=(np.arange(128*160,dtype=np.uint16).reshape(128,160)*3)
    with tifffile.TiffWriter(path,bigtiff=big) as w:
        w.write(a,tile=(32,32),compression="deflate",subifds=1,photometric="minisblack")
        w.write(a[::2,::2],tile=(32,32),compression="deflate",subfiletype=1,photometric="minisblack")
    with open_slide(path) as r:
        assert len(r.info.levels)==2
        np.testing.assert_array_equal(r.read_region(Region(0,25,29,49,43))[0],a[29:72,25:74])
        np.testing.assert_array_equal(r.read_region(Region(1,7,11,15,19))[0],a[::2,::2][11:30,7:22])
    with pytest.raises(RegionTooLarge):
        open_slide(path,max_chunk_bytes=10)


def test_compressed_rgb(tmp_path):
    pytest.importorskip("zarr")
    p=tmp_path/"rgb.tif"
    a=np.arange(48*64*3,dtype=np.uint8).reshape(48,64,3)
    tifffile.imwrite(p,a,tile=(16,16),compression="deflate",photometric="rgb")
    with open_slide(p) as r:
        np.testing.assert_array_equal(r.read_region(Region(0,10,11,19,21),[2,0]),a[11:32,10:29][:,:,[2,0]].transpose(2,0,1))


@pytest.mark.parametrize("name,expected",[("a.VSI","bioformats"),("a.xlef","bioformats"),("a.svs","openslide"),("a.ome.tiff","tiled-tiff")])
def test_routing(name,expected):
    assert select_backend(name)==expected


def test_ets_and_explicit_selection():
    with pytest.raises(ReaderError):
        select_backend("frame.ets")
    with pytest.raises(ReaderError):
        open_slide("a.xlef")
