import pytest
from bioslide.legacy_annotations import candidates,read_caseviewer,merge_reviewed
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi,overlaps
from bioslide.roi_archive import encode_archive,decode_archive

def test_caseviewer_subset(tmp_path):
    path=tmp_path/"slide.mrxs"
    path.write_bytes(b"fixture")
    side=path.with_suffix("");side.mkdir()
    (side/"Slidedat.ini").write_text("[fixture]",encoding="utf-8")
    (side/"Index.dat").write_bytes(b"synthetic index")
    xml=tmp_path/"slide_Annotations.xml"
    xml.write_text('<root><destination><annotations><annotation name="用于SFTPC单染" type="Rectangle"><p x="10" y="20"/><p x="50" y="20"/><p x="50" y="60"/><p x="10" y="60"/><p x="10" y="20"/></annotation><annotation name="unsupported" type="ellipse"><p x="1" y="2"/><p x="2" y="3"/></annotation></annotations></destination></root>',encoding="utf-8")
    assert candidates(path)==(xml,)
    with SyntheticReader(width=200,height=200) as reader:
        rows,issues=read_caseviewer(xml,reader.info,sx=2,sy=2,dx=5,dy=0)
        assert len(rows)==len(issues)==1
        r=rows[0]
        assert (r.cx,r.cy,r.width,r.height)==(65,80,80,80)
        assert r.legacy_name=="用于SFTPC单染"
        assert overlaps(fixed_roi(65,80,20,20,0,"pixels",reader.info),rows)
        assert merge_reviewed(rows,rows,reader.info)==rows
        assert decode_archive(path,reader,encode_archive(path,reader,rows))==rows
        shifted,_=read_caseviewer(xml,reader.info,sx=2,sy=2,dx=6,dy=0)
        with pytest.raises(ValueError):
            merge_reviewed(rows,shifted,reader.info)

def test_reject_unknown_and_outside(tmp_path):
    p=tmp_path/"x.xml"
    with SyntheticReader(width=100,height=100) as r:
        p.write_text("<!DOCTYPE a [<!ENTITY x 'bad'>]><a/>")
        with pytest.raises(ValueError):
            read_caseviewer(p,r.info)
        p.write_text("<unknown/>")
        with pytest.raises(ValueError):
            read_caseviewer(p,r.info)
        p.write_text('<destination><annotations><a name="outside" type="rect"><p x="80" y="80"/><p x="120" y="80"/><p x="120" y="120"/><p x="80" y="120"/></a></annotations></destination>')
        rows,issues=read_caseviewer(p,r.info)
        assert not rows and len(issues)==1
