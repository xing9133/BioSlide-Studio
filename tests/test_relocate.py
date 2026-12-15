import numpy as np
import pytest
from PIL import Image
from bioslide.reader import SlideReader,SlideInfo,Level
from bioslide.relocate import ncc,find_candidates,load_query

class ArrayReader(SlideReader):
    def __init__(self,a):
        self.a=a
        self.calls=[]
        super().__init__(SlideInfo((Level(a.shape[1],a.shape[0]),),("signal",),a.dtype.name))
    def _read_region(self,r,channels):
        self.calls.append(r)
        return self.a[r.y:r.y+r.height,r.x:r.x+r.width][None].copy()

def test_match_across_search_block_and_linear_intensity():
    rng=np.random.default_rng(103)
    a=rng.integers(0,4096,(700,900),dtype=np.uint16)
    q=a[487:557,498:578].astype(np.float32)*2+800
    with ArrayReader(a) as r:
        rows=find_candidates(r,q,0,80,70,source="old.png")
        assert rows[0].box==(498,487,578,557)
        assert rows[0].score==pytest.approx(1,abs=1e-7)
        assert len(rows)==5
        assert max(x.width for x in r.calls)<=512+384
        assert rows[0].roi.legacy_source.startswith("crop-match:")
        assert rows[0].roi.export_count==0

def test_ambiguity_and_scope():
    rng=np.random.default_rng(4)
    a=rng.integers(0,65535,(300,400),dtype=np.uint16)
    q=a[40:80,60:100].copy()
    a[150:190,200:240]=q
    with ArrayReader(a) as r:
        rows=find_candidates(r,q,0,40,40)
        assert {m.box for m in rows[:2]}=={(60,40,100,80),(200,150,240,190)}
        assert rows[0].score==pytest.approx(rows[1].score,abs=1e-7)
        rows=find_candidates(r,q,0,40,40,bounds=(0,0,150,120))
        assert rows[0].box==(60,40,100,80)
        with pytest.raises(ValueError):
            find_candidates(r,np.zeros((40,40)),0,40,40)

def test_query_and_budget(tmp_path):
    a=np.zeros((50,60,3),dtype=np.uint8)
    a[:,:,1]=np.arange(60,dtype=np.uint8)
    p=tmp_path/"old.png"
    Image.fromarray(a).save(p)
    np.testing.assert_array_equal(load_query(p,"green",90),np.rot90(a[:,:,1]))
    with ArrayReader(np.zeros((100,100),np.uint8)) as r:
        with pytest.raises(ValueError,match="金字塔"):
            find_candidates(r,a[:,:,1],0,500,500)
    with pytest.raises(ValueError):
        ncc(np.ones((40,40)),np.ones((24,24)))
