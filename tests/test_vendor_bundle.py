import os
import pytest
from bioslide.reader import ReaderError,SyntheticReader
from bioslide.vendor_bundle import fingerprint,require_version
from bioslide.open_slide import select_backend
from bioslide.roi_archive import source_signature

def test_tissuefaxs_version_gate():
    assert select_backend("test.aqproj")=="bioformats"
    assert select_backend("test.tfcyto")=="bioformats"
    for version in ("8.3.0","8.4.0","unknown"):
        with pytest.raises(ReaderError,match="8.5"):require_version("a.aqproj",version)
    require_version("a.aqproj","8.5.0")
    require_version("a.xlef","8.3.0")

def test_companion_identity(tmp_path):
    root=tmp_path/"project";root.mkdir()
    p=root/"a.xlef";p.write_bytes(b"<project/>")
    q=root/"a.lof";q.write_bytes(b"data")
    used=[str(p),str(q)]
    a=fingerprint(p,used)
    assert fingerprint(p,[q.name,p.name,q.name])==a
    with SyntheticReader(width=100,height=100) as r:
        r.used_files=used;r.opening_bundle=a
        assert source_signature(p,r)["bundle"]==a
        q.write_bytes(b"changed")
        with pytest.raises(ValueError):source_signature(p,r)
    q.unlink()
    with pytest.raises(ReaderError):fingerprint(p,used)
    with pytest.raises(ReaderError):fingerprint(p,[p])
    other=tmp_path/"outside.lof";other.write_bytes(b"outside")
    with pytest.raises(ReaderError):fingerprint(p,[other])

def test_metadata_content_same_size_and_time(tmp_path):
    p=tmp_path/"a.xlif";p.write_bytes(b"<a/>")
    q=tmp_path/"a.lof";q.write_bytes(b"data")
    before=fingerprint(p,[q])
    s=p.stat();p.write_bytes(b"<b/>");os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns))
    assert fingerprint(p,[q])!=before
