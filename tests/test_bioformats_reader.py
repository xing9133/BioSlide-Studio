import os
import numpy as np
import pytest
import tifffile
from bioslide.reader import Region, ReaderError
from bioslide.bioformats_reader import BioFormatsReader, _decode


@pytest.mark.parametrize("little", [True, False])
@pytest.mark.parametrize("interleaved", [True, False])
def test_decode(little, interleaved):
    native = np.arange(3*4*5,dtype=np.uint16).reshape(3,4,5)*1000
    wire = native.transpose(1,2,0) if interleaved else native
    raw = wire.astype("<u2" if little else ">u2").tobytes()
    np.testing.assert_array_equal(_decode(raw,5,4,3,np.dtype("u2"),little,interleaved),native)


def test_truncated():
    with pytest.raises(ReaderError):
        _decode(b"abc",4,4,1,np.dtype("u1"),True,False)


@pytest.mark.skipif(not os.environ.get("BIOSLIDE_BF_JAR"), reason="external JAR not configured")
def test_real_java_ome_roi(tmp_path):
    jar = os.environ["BIOSLIDE_BF_JAR"]
    path = tmp_path / "test.ome.tif"
    a = np.arange(2*2*3*17*23,dtype=np.uint16).reshape(2,2,3,17,23)
    tifffile.imwrite(path,a,ome=True,photometric="minisblack",metadata={
        "axes":"TZCYX","PhysicalSizeX":0.25,"PhysicalSizeXUnit":"µm",
        "PhysicalSizeY":0.5,"PhysicalSizeYUnit":"µm",
        "Channel":{"Name":["DAPI","FITC","Cy3"]}})
    with BioFormatsReader(path,jar=jar,series=0,z=1,t=1) as r:
        assert r.info.channels == ("DAPI","FITC","Cy3")
        assert r.info.pixel_size_x_um == pytest.approx(0.25)
        assert r.info.pixel_size_y_um == pytest.approx(0.5)
        assert r.size_z == 2 and r.size_t == 2
        np.testing.assert_array_equal(r.read_region(Region(0,4,3,7,8),[2,0]),
                                      a[1,1,[2,0],3:11,4:11])
    with pytest.raises(ValueError):
        BioFormatsReader(path,jar=jar,series=0,z=2,t=0)


@pytest.mark.skipif(not os.environ.get("BIOSLIDE_BF_JAR"), reason="external JAR not configured")
def test_real_java_rgb(tmp_path):
    path = tmp_path / "rgb.tif"
    a = np.arange(13*19*3,dtype=np.uint8).reshape(13,19,3)
    tifffile.imwrite(path,a,photometric="rgb")
    with BioFormatsReader(path,jar=os.environ["BIOSLIDE_BF_JAR"],series=0,z=0,t=0) as r:
        np.testing.assert_array_equal(r.read_region(Region(0,2,3,6,5),[2,0]),
                                      a[3:8,2:8][:,:,[2,0]].transpose(2,0,1))
