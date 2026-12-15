import base64,json,hashlib
from dataclasses import replace
import pytest
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.roi_export import export_batch
from bioslide.fluorescence import ChannelStyle
from bioslide.image_layout_bridge import list_bundles,build_project

def make_fixture(root):
    root.mkdir(exist_ok=True)
    with SyntheticReader(width=200,height=200) as r:
        rows=[replace(fixed_roi(50,60,40,40,0,"pixels",r.info),group="Control"),
              replace(fixed_roi(140,130,48,40,0,"pixels",r.info),group="Model")]
        styles=(ChannelStyle(True,(0,0,255),0,1000),ChannelStyle(True,(0,255,0),0,2000))
        export_batch(r,rows,root/"batch",source="fixture.tif",native=False,styles=styles,aliases=["DAPI","IBA1"],scale=False,labels=False)
    return list_bundles(root/"batch")

def test_native_matrix_project(tmp_path):
    paths=make_fixture(tmp_path)
    out=tmp_path/"figure"
    result=build_project(paths,out,mode="if")
    assert result["cols"]==["DAPI","IBA1","Merge"] and result["images"]==6
    p=json.loads((out/"assay-matrix.json").read_text(encoding="utf-8"))
    meta=json.loads((out/"bioslide-sources.json").read_text(encoding="utf-8"))
    assert len(p["cells"])==6 and p["settings"]["fit"]=="contain" and p["settings"]["scaleOn"] is False
    for s,m in zip(p["sources"],meta["sources"]):
        raw=base64.b64decode(s["data"].split(",")[1])
        from pathlib import Path
        assert raw==Path(m["display_png"]).read_bytes()
        assert s["id"]==m["id"] and hashlib.sha256(raw).hexdigest()==s["sha256"]==m["sha256"]
        assert m["biological_replicate"] is None
    with pytest.raises(FileExistsError):build_project(paths,out,mode="if")
    with pytest.raises(ValueError):build_project(paths,tmp_path/"wrong",mode="ihc")
    with pytest.raises(ValueError):build_project([paths[0],paths[0]],tmp_path/"duplicate",mode="if")
    (paths[0].parent/"display_C01.png").write_bytes(b"bad")
    with pytest.raises(Exception):build_project(paths,tmp_path/"bad",mode="if")
    assert not (tmp_path/"bad").exists()
