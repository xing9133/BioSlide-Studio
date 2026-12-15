import pytest
from bioslide.geometry import scale_bar

def test_anisotropic_rotation():
    length,pixels=scale_bar(.25,.5,1,0,140)
    assert (length,pixels)==(20,80)
    length,pixels=scale_bar(.25,.5,1,90,140)
    assert (length,pixels)==pytest.approx((50,100))
    length,pixels=scale_bar(.25,.5,2,37,140)
    import math
    assert length==pytest.approx(pixels*math.hypot(.25*math.cos(math.radians(37)),.5*math.sin(math.radians(37)))/2)
    assert scale_bar(None,.5,1,0) is None
