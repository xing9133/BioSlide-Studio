import numpy as np
import pytest
from bioslide.fluorescence import ChannelStyle,default_styles,compose

def test_merge_and_native_unchanged():
    a=np.array([[0,32768,65535]],dtype=np.uint16)
    b=np.array([[65535,32768,0]],dtype=np.uint16)
    styles=(ChannelStyle(True,(255,0,0),0,65535),ChannelStyle(True,(0,255,0),0,65535))
    result=compose(iter((a,b)),styles,1,3)
    assert result.tolist()==[[[0,255,0],[128,128,0],[255,0,0]]]
    assert a.tolist()==[[0,32768,65535]]
    assert a.dtype==np.uint16

def test_saturation_and_empty():
    s=ChannelStyle(True,(255,255,255),0,1)
    assert compose([np.ones((1,1)),np.ones((1,1))],[s,s],1,1).tolist()==[[[255,255,255]]]
    assert not compose([],[],2,3).any()
    with pytest.raises(ValueError):
        compose([], [s],1,1)

def test_defaults_and_validation():
    a=default_styles(["DAPI","FITC","Cy3","Cy5"],"uint16")
    assert a[0].color[2]==255 and a[1].color[1]==255 and a[2].color[0]==255
    assert a[3].color==(255,0,255)
    assert all(s.high==65535 and s.low==0 for s in a)
    with pytest.raises(ValueError):
        ChannelStyle(True,(255,0,0),2,1)


def test_gamma_window_and_sampling():
    from bioslide.reader import SyntheticReader
    from bioslide.fluorescence import sample_histogram
    style=ChannelStyle(True,(255,255,255),100,500,2)
    a=np.array([[100,200,500]],dtype=np.uint16)
    assert compose([a],[style],1,3)[0,:,0].tolist()==[0,128,255]
    with SyntheticReader(width=512,height=512) as r:
        s=sample_histogram(r,0)
        assert s["n"]<=147456
        assert s["level"]==1
        assert sum(s["counts"])==s["n"]
        assert s["low"]<s["high"]
        assert s==sample_histogram(r,0)


def test_auto_display_preserves_weak_unsigned_signal():
    from bioslide.fluorescence import auto_display_styles
    from bioslide.reader import SlideInfo,Level
    class DimReader:
        info=SlideInfo((Level(128,128),),('DAPI',),'uint16')
        def read_region(self,region,channels):
            return np.linspace(50,1000,128*128,dtype=np.uint16).reshape(1,128,128)
    style=auto_display_styles(DimReader())[0]
    assert style.low==0 and 900<style.high<1100 and style.gamma>1
    raw=np.array([[50,1000]],dtype=np.uint16)
    out=compose([raw],[style],1,2)
    assert out[0,0,2]>0 and out[0,1,2]>240
    assert raw.tolist()==[[50,1000]]
