import json
import pytest
from bioslide.project_recovery import Recovery
from bioslide.project_archive import placeholder,save_project,load_project

def test_recovery_preserves_manual_project(tmp_path):
    a=placeholder(tmp_path/"a.tif")
    b=placeholder(tmp_path/"b.tif")
    manual=tmp_path/"manual.bioslide";save_project(manual,[a])
    raw=manual.read_bytes()
    r=Recovery(tmp_path/"recovery")
    assert r.save([a])
    assert not r.save([a])
    assert r.save([a,b])
    assert r.read()==[a,b]
    assert manual.read_bytes()==raw
    before=r.path.read_bytes()
    with pytest.raises(ValueError):r.save([a,a])
    assert r.path.read_bytes()==before
    r.path.write_bytes(b"external change")
    with pytest.raises(ValueError):r.save([a])
    assert r.path.read_bytes()==b"external change"
    r2=Recovery(tmp_path/"recovery");assert r2.save([a])
    assert r2.path!=r.path
    assert not list(r.folder.glob("*.tmp"))
