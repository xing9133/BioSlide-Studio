import os
import numpy as np
import pytest
import tifffile
from bioslide.reader import Level,SlideInfo,Region,SyntheticReader
from bioslide.metadata import ome_metadata
from bioslide.tiles import choose_level,visible_tiles


def test_ome_units_and_names():
    xml='<OME><Image><Pixels PhysicalSizeX="250" PhysicalSizeXUnit="nm" PhysicalSizeY="0.0005" PhysicalSizeYUnit="mm"><Channel Name="DAPI"/><Channel Name="FITC"/></Pixels></Image></OME>'
    assert ome_metadata(xml,0,2)==(.25,.5,("DAPI","FITC"))
    assert ome_metadata(xml,1,2)==(None,None,None)
    assert ome_metadata(xml.replace('nm','bad'),0,2)[0] is None


def test_tiff_calibration(tmp_path):
    pytest.importorskip("zarr")
    from bioslide.open_slide import open_slide
    path=tmp_path/"physical.tif"
    tifffile.imwrite(path,np.zeros((32,32),dtype=np.uint16),resolution=(40000,20000),resolutionunit="CENTIMETER")
    with open_slide(path) as r:
        assert r.info.pixel_size_x_um==.25
        assert r.info.pixel_size_y_um==.5
    path=tmp_path/"named.ome.tif"
    tifffile.imwrite(path,np.zeros((2,32,32),dtype=np.uint16),ome=True,photometric="minisblack",metadata={
        "axes":"CYX","PhysicalSizeX":.3,"PhysicalSizeY":.4,"Channel":{"Name":["DAPI","FITC"]}})
    with open_slide(path) as r:
        assert r.info.channels==("DAPI","FITC")
        assert r.info.pixel_size_x_um==.3 and r.info.pixel_size_y_um==.4


def test_tile_edges_and_budget():
    info=SlideInfo((Level(1000,800),Level(250,200,4,4)),("A",),"uint16")
    assert choose_level(info,3.9)==0
    assert choose_level(info,4)==1
    assert visible_tiles(info,1,(990,790,1200,1200),128)==(Region(1,128,128,122,72),)
    assert visible_tiles(info,1,(-20,-20,-1,-1))==()
    with pytest.raises(ValueError):
        visible_tiles(info,0,(0,0,1000,800),16,max_tiles=10)


@pytest.mark.skipif(not os.environ.get("BIOSLIDE_BF_JAR"),reason="Java fixture not configured")
def test_java_series_listing(tmp_path):
    from bioslide.bioformats_reader import list_series
    path=tmp_path/"multi.ome.tif"
    with tifffile.TiffWriter(path,ome=True) as w:
        w.write(np.zeros((16,24),dtype=np.uint16),metadata={"axes":"YX","Name":"first"})
        w.write(np.zeros((32,40),dtype=np.uint16),metadata={"axes":"YX","Name":"second"})
    rows=list_series(path,jar=os.environ["BIOSLIDE_BF_JAR"])
    assert [(r["width"],r["height"]) for r in rows]==[(24,16),(40,32)]
    assert [r["name"] for r in rows]==["first","second"]
