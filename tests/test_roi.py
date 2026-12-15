import numpy as np
import pytest
from bioslide.reader import SyntheticReader,SlideInfo,Level,Region
from bioslide.roi import fixed_roi,dragged_roi,physical_size,fits,native_region,extract_native

def test_exact_native_crop():
    with SyntheticReader(width=1000,height=800) as r:
        roi=fixed_roi(200,300,128,64,0,"pixels",r.info)
        assert native_region(roi,r.info)==Region(0,136,268,128,64)
        a=extract_native(r,roi,[1])
        np.testing.assert_array_equal(a,r.read_region(Region(0,136,268,128,64),[1]))

def test_physical_size_anisotropic():
    info=SlideInfo((Level(5000,5000),),("A",),"uint16",.25,.5)
    r=fixed_roi(2000,2000,500,500,0,"micrometres",info)
    assert (r.width,r.height)==(2000,1000)
    assert physical_size(r,info)==(500,500)
    r=fixed_roi(2000,2000,500,500,90,"micrometres",info)
    assert (r.width,r.height)==(1000,2000)
    with pytest.raises(ValueError):
        native_region(r,info)
    with pytest.raises(ValueError):
        fixed_roi(20,20,10,10,0,"micrometres",SlideInfo(info.levels,info.channels,info.dtype))

def test_rotated_bounds():
    info=SlideInfo((Level(100,100),),("A",),"uint8")
    r=dragged_roi((30,30),(70,70),40,20,37)
    assert fits(r,info)
    a,b,_,_=r.corners()
    assert np.hypot(b[0]-a[0],b[1]-a[1])==pytest.approx(40)
    assert not fits(fixed_roi(5,5,40,20,37,"pixels",info),info)
    with pytest.raises(ValueError):
        dragged_roi((1,1),(1,1),0,0,0)


def test_overlap_rotated_and_touching():
    from bioslide.roi import intersection_area,overlaps
    info=SlideInfo((Level(1000,1000),),("A",),"uint8")
    a=fixed_roi(100,100,40,40,0,"pixels",info)
    b=fixed_roi(120,100,40,40,0,"pixels",info)
    c=fixed_roi(140,100,40,40,0,"pixels",info)
    d=fixed_roi(100,100,20,20,37,"pixels",info)
    assert intersection_area(a,b)==pytest.approx(800)
    assert not overlaps(a,[c])
    assert intersection_area(a,d)==pytest.approx(400)
    assert overlaps(a,[b,d])==[(0,.5,.5),(1,pytest.approx(.25),pytest.approx(1))]
    assert intersection_area(a,a)==pytest.approx(1600)

def test_annotation_archive_signature(tmp_path):
    from dataclasses import replace
    from bioslide.roi_archive import archive_key,encode_archive,decode_archive
    path=tmp_path/"source.tif"
    path.write_bytes(b"first")
    with SyntheticReader(width=100,height=100) as reader:
        r=replace(fixed_roi(50,50,20,20,0,"pixels",reader.info),group="Model",label="CA1-01")
        record=encode_archive(path,reader,[r])
        assert decode_archive(path,reader,record)==[r]
        key=archive_key(path,reader)
        path.write_bytes(b"changed size")
        assert archive_key(path,reader)!=key
        with pytest.raises(ValueError):
            decode_archive(path,reader,record)
