import json
import shutil
from dataclasses import replace
import pytest
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.project_archive import capture,placeholder,save_project,load_project,restore_entry,local_entry
from bioslide.fluorescence import default_styles
from bioslide.display_recipe import make_recipe

class Point:
    def x(self): return 40.
    def y(self): return 50.

def test_project_roundtrip(tmp_path):
    p=tmp_path/"a.tif"
    q=tmp_path/"b.tif"
    p.write_bytes(b"image")
    q.write_bytes(b"other")
    with SyntheticReader(width=200,height=200) as r:
        roi=replace(fixed_roi(100,100,40,30,0,"pixels",r.info),group="Control",note="肺组织",export_count=2)
        recipe=make_recipe(r.info,"fluorescence",default_styles(r.info.channels,r.info.dtype))
        entry=capture(p,r,[roi],(Point(),2.,37.,(0,),False,True),1.5,recipe)
        f=tmp_path/"study.bioslide"
        save_project(f,[entry,placeholder(q)])
        data=load_project(f)
        rows,view,style=restore_entry(data[0],p,r,[])
        assert rows==[roi] and view["view"][2]==3 and style==recipe
        assert data[1]["archive"] is None
        with pytest.raises(FileExistsError):
            save_project(f,data)
        with pytest.raises(ValueError):
            restore_entry(data[0],p,r,[replace(roi,note="changed")])
        dest=tmp_path/"moved.tif"
        shutil.copyfile(p,dest)
        with pytest.raises(ValueError):
            restore_entry(data[0],dest,r,[])
        assert restore_entry(data[0],dest,r,[],relinked=True)[0]==[roi]
        dest.write_bytes(b"different")
        with pytest.raises(ValueError):
            restore_entry(data[0],dest,r,[],relinked=True)

def test_local_archive_and_duplicate(tmp_path):
    p=tmp_path/"a.tif"
    p.write_bytes(b"file")
    with SyntheticReader(width=100,height=100) as r:
        roi=fixed_roi(50,50,20,20,0,"pixels",r.info)
        entry=capture(p,r,[roi],(Point(),1.,0.,(0,),False,False),1.,None)
        assert local_entry(p,[entry["archive"]])["archive"]==entry["archive"]
        assert local_entry(p,[])["archive"] is None
        with pytest.raises(ValueError):
            save_project(tmp_path/"dup.bioslide",[entry,entry])
        p.write_bytes(b"changed")
        with pytest.raises(ValueError):
            local_entry(p,[entry["archive"]])


def test_legacy_single_scene_project(tmp_path):
    from bioslide.roi_archive import encode_archive
    p=tmp_path/"old.tif"
    p.write_bytes(b"same")
    with SyntheticReader(width=100,height=100) as r:
        roi=fixed_roi(50,50,20,20,0,"pixels",r.info)
        entry={"path":str(p.resolve()),"archive":encode_archive(p,r,[roi]),"view":None,"recipe":None}
        r.series=0
        r._series_count=1
        assert restore_entry(entry,p,r,[])[0]==[roi]
        r._series_count=2
        with pytest.raises(ValueError):
            restore_entry(entry,p,r,[])


def test_project_result_receipts_preserve_and_detach(tmp_path):
    from bioslide.result_registry import validate_receipts,recheck,index_key
    from bioslide.roi_archive import source_signature,archive_key
    p=tmp_path/"a.tif";p.write_bytes(b"fixture")
    with SyntheticReader(width=200,height=200) as r:
        roi=fixed_roi(100,100,40,40,0,"pixels",r.info)
        entry=capture(p,r,[roi],(Point(),1.,0.,(0,),False,False),1.,None)
        sig=source_signature(p,r)
        assert index_key(sig)==archive_key(p,r).replace("roi_annotations/","analysis_receipts/",1)
        refs=[dict(handoff=str(tmp_path/"handoff"),result=str(tmp_path/"result"),engine="quant-pro",
                   handoff_sha256="a"*64,records_sha256="b"*64,source=sig)]
        entry["result_receipts"]=refs
        f=tmp_path/"study.bioslide"
        save_project(f,[entry])
        data=load_project(f)[0]
        assert data["result_receipts"]==refs
        assert restore_entry(data,p,r,[])[0]==[roi]
        moved=tmp_path/"moved.tif";shutil.copyfile(p,moved)
        assert restore_entry(data,moved,r,[],relinked=True)[0]==[roi]
        assert validate_receipts(refs,source_signature(moved,r),allow_detached=True)==refs
        valid,issues=recheck(refs,moved,r,[roi])
        assert not valid and "身份已变更" in issues[0]
        invalid={**refs[0],"source":{**sig,"width":999}}
        with pytest.raises(ValueError):
            save_project(tmp_path/"invalid.bioslide",[{**entry,"result_receipts":[invalid]}])
