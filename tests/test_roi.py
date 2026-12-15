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
