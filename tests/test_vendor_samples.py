"""Real-file smoke tests. Not an independent accuracy certification."""
import os
import numpy as np
import pytest
from bioslide.bioformats_reader import BioFormatsReader
from bioslide.reader import Region


@pytest.mark.parametrize("env",["BIOSLIDE_VSI","BIOSLIDE_XLEF","BIOSLIDE_TISSUEFAXS"])
def test_real_vendor_dataset(env):
    path=os.environ.get(env)
    jar=os.environ.get("BIOSLIDE_BF_JAR")
    if not path or not jar:
        pytest.skip("local vendor dataset or Bio-Formats JAR not configured")
    with BioFormatsReader(path,jar=jar,series=0,z=0,t=0) as r:
        count=r.series_count
    successful=[]
    for series in range(count):
        with BioFormatsReader(path,jar=jar,series=series,z=0,t=0) as r:
            from bioslide.roi_archive import source_signature
            before=source_signature(path,r)
            lv=r.info.levels[0]
            w,h=min(128,lv.width),min(128,lv.height)
            x,y=(lv.width-w)//2,(lv.height-h)//2
            a=r.read_region(Region(0,x,y,w,h))
            b=r.read_region(Region(0,x,y,w,h))
            np.testing.assert_array_equal(a,b)
            assert a.shape==(len(r.info.channels),h,w)
            if w>=2:
                left=r.read_region(Region(0,x,y,w//2,h))
                np.testing.assert_array_equal(left,a[:,:,:w//2])
            assert source_signature(path,r)==before
            successful.append((series,lv.width,lv.height,str(a.dtype),float(np.std(a))))
            print(env,series,r.info,"used files",r.used_files)
    assert successful
    assert any(s[4]>0 for s in successful), "all sampled regions constant"
