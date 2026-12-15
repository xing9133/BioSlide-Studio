import hashlib
import numpy as np
import pytest
import tifffile
from bioslide.reader import Region, UnsupportedLayout
from bioslide.tiff_reader import MappedTiffReader


def test_native_tiff_roi_and_read_only(tmp_path):
    path = tmp_path / "native.tif"
    a = np.arange(32*24, dtype=np.uint16).reshape(24,32)
    tifffile.imwrite(path, a)
    before = hashlib.sha256(path.read_bytes()).digest()
    with MappedTiffReader(path) as reader:
        data = reader.read_region(Region(0,5,7,8,9))
        assert data.dtype == np.uint16
        assert reader.info.pixel_size_x_um is None
        np.testing.assert_array_equal(data[0], a[7:16,5:13])
        data[:] = 0
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_rgb(tmp_path):
    path = tmp_path / "rgb.tif"
    a = np.arange(12*16*3,dtype=np.uint8).reshape(12,16,3)
    tifffile.imwrite(path,a,photometric="rgb")
    with MappedTiffReader(path) as reader:
        result = reader.read_region(Region(0,3,4,5,6), [2,0])
    np.testing.assert_array_equal(result, a[4:10,3:8][:,:,[2,0]].transpose(2,0,1))


def test_compressed_refused(tmp_path):
    path = tmp_path / "compressed.tif"
    tifffile.imwrite(path, np.zeros((32,32), dtype=np.uint16), compression="deflate")
    with pytest.raises(UnsupportedLayout):
        MappedTiffReader(path)
