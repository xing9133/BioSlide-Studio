"""CPU preview microbenchmark; descriptive numbers, not end-user FPS."""
import os,time,json
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import numpy as np
from bioslide.viewer import preview_rgb
def baseline(p):
    limits=np.iinfo(p.dtype)
    a=np.rint(np.clip((p.astype(np.float64)-limits.min)/(float(limits.max)-limits.min),0,1)*255).astype(np.uint8)
    if a.shape[0]==1:a=np.repeat(a,3,axis=0)
    return np.ascontiguousarray(a.transpose(1,2,0))
def elapsed(fn,a):
    values=[]
    for _ in range(5):
        t=time.perf_counter()
        for i in range(100):fn(a)
        values.append((time.perf_counter()-t)*10)
    return float(np.median(values))
rng=np.random.default_rng(9133)
out=[]
for dtype in (np.uint8,np.uint16):
    for channels in (1,3):
        a=rng.integers(0,np.iinfo(dtype).max+1,size=(channels,256,256),dtype=dtype)
        np.testing.assert_array_equal(preview_rgb(a),baseline(a))
        old=elapsed(baseline,a);new=elapsed(preview_rgb,a)
        out.append({"dtype":str(a.dtype),"channels":channels,"tile":"256x256","baseline_ms":old,"optimized_ms":new,"ratio":old/new})
print(json.dumps({"scope":"CPU preview microbenchmark only; not decoder throughput, total RSS or physical Windows FPS","results":out},indent=2))
