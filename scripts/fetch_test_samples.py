"""Fetch explicit public test fixtures, not user data. Keep vendor hierarchy."""
import hashlib
from pathlib import Path
import urllib.request
import sys
import time
import http.client

ROOT=Path("test-data")
VSI="https://downloads.openmicroscopy.org/images/CellSens/zenodo-17590655/"
SVS="https://openslide.cs.cmu.edu/download/openslide-testdata/Aperio/CMU-1-Small-Region.svs"
FILES={
 "vsi":[(VSI+"metadataTest_01.vsi","vsi/metadataTest_01.vsi",109714,None),
        (VSI+"_metadataTest_01_/stack1/frame_t_0.ets","vsi/_metadataTest_01_/stack1/frame_t_0.ets",20225812,None),
        (VSI+"readme.txt","vsi/readme.txt",301,None),
        (VSI+"COPYING","vsi/COPYING",18652,None)],
 "svs":[(SVS,"svs/CMU-1-Small-Region.svs",None,"ed92d5a9f2e86df67640d6f92ce3e231419ce127131697fbbce42ad5e002c8a7")]
}
def fetch_once(url,rel,size,digest):
    path=ROOT/rel
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+".part")
    h=hashlib.sha256()
    total=0
    try:
        with urllib.request.urlopen(url,timeout=60) as src, temp.open("wb") as dst:
            while block:=src.read(1024*1024):
                total+=len(block)
                if total>32*1024**2 or (size is not None and total>size):
                    raise ValueError("fixture size exceeds expected limit")
                h.update(block)
                dst.write(block)
        if (size is not None and total!=size) or (digest and h.hexdigest()!=digest):
            raise ValueError("fixture integrity check failed")
        temp.replace(path)
        print(rel,total,h.hexdigest())
    finally:
        temp.unlink(missing_ok=True)

def fetch(*spec):
    for attempt in range(4):
        try:
            return fetch_once(*spec)
        except (OSError,ValueError,http.client.HTTPException) as exc:
            print(f"fixture attempt {attempt+1}: {exc}",flush=True)
            if attempt==3:
                raise
            time.sleep(2**attempt)

if __name__=="__main__":
    for spec in FILES[sys.argv[1]]:
        fetch(*spec)
