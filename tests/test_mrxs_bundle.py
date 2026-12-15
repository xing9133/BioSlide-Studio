import os
import pytest
from bioslide.mrxs_bundle import fingerprint
from bioslide.reader import ReaderError,SyntheticReader
from bioslide.roi_archive import source_signature
from bioslide.ssi import copy_slide

def fixture(root):
    p=root/"sample.mrxs";p.write_bytes(b"placeholder")
    side=p.with_suffix("");side.mkdir()
    (side/"Slidedat.ini").write_text("[fixture]",encoding="utf-8")
    (side/"Index.dat").write_bytes(b"index")
    (side/"Data0000.dat").write_bytes(b"data")
    return p

def test_missing_and_changed_companions(tmp_path):
    p=tmp_path/"missing.mrxs";p.write_bytes(b"fixture")
    with pytest.raises(ReaderError):fingerprint(p)
    p=fixture(tmp_path);side=p.with_suffix("")
    sig=fingerprint(p)
    with SyntheticReader(width=200,height=200) as r:
        r.opening_bundle=sig
        assert source_signature(p,r)["bundle"]==sig
        copied=copy_slide(p,tmp_path/"copy")
        assert fingerprint(copied)==sig
        (side/"Data0000.dat").write_bytes(b"changed data")
        assert fingerprint(p)!=sig
        with pytest.raises(ValueError):source_signature(p,r)
    (side/"Slidedat.ini").unlink()
    with pytest.raises(ReaderError):fingerprint(p)

def test_ini_content_even_preserved_timestamp(tmp_path):
    p=fixture(tmp_path);ini=p.with_suffix("")/"Slidedat.ini"
    before=fingerprint(p);s=ini.stat()
    ini.write_bytes(b"[another]")
    os.utime(ini,ns=(s.st_atime_ns,s.st_mtime_ns))
    assert fingerprint(p)!=before


def test_missing_companion_during_open_signature(tmp_path):
    p=fixture(tmp_path)
    with SyntheticReader(width=100,height=100) as r:
        r.opening_bundle=fingerprint(p)
        (p.with_suffix("")/"Slidedat.ini").unlink()
        with pytest.raises(ValueError,match="MRXS"):source_signature(p,r)
