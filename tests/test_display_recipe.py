import numpy as np
import pytest
import json
from bioslide.reader import SlideInfo,Level
from bioslide.fluorescence import default_styles
from bioslide.display_recipe import BrightfieldStyle,adjust_rgb,make_recipe,parse_recipe

def test_rgb_neutral_and_adjustment():
    rgb=np.array([[[255,0,0],[100,100,100],[0,0,0]]],dtype=np.uint8)
    before=rgb.copy()
    np.testing.assert_array_equal(adjust_rgb(rgb,BrightfieldStyle()),rgb)
    a=adjust_rgb(rgb,BrightfieldStyle(saturation=0))
    assert a[0,0].tolist()==[76,76,76]
    assert a[0,1].tolist()==[100,100,100]
    np.testing.assert_array_equal(rgb,before)
    with pytest.raises(ValueError):
        BrightfieldStyle(gamma=0)

def test_recipe_roundtrip_and_rejection():
    info=SlideInfo((Level(10,10),),("DAPI","FITC"),"uint16")
    styles=default_styles(info.channels,info.dtype)
    r=json.loads(json.dumps(make_recipe(info,"fluorescence",styles)))
    assert parse_recipe(r,info)==("fluorescence",styles)
    other=SlideInfo(info.levels,("FITC","DAPI"),"uint16")
    with pytest.raises(ValueError):
        parse_recipe(r,other)
    with pytest.raises(ValueError):
        parse_recipe(r,SlideInfo(info.levels,info.channels,"uint8"))
