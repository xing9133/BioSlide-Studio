import pytest
from bioslide.legacy_annotations import candidates,read_caseviewer,read_mrxs_caseviewer,merge_reviewed
from bioslide.reader import SyntheticReader,SlideInfo,Level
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


def test_embedded_caseviewer_mrxs_polygon(tmp_path):
    path=tmp_path/'slide.mrxs';path.write_bytes(b'fixture')
    side=path.with_suffix('');side.mkdir()
    (side/'Slidedat.ini').write_text('[GENERAL]\nSLIDE_VERSION=01.03',encoding='ascii')
    (side/'Index.dat').write_bytes(b'index')
    caption='\u7528\u4e8e\u9020\u6a21'
    xml=(f'<data><object_privilege/><slide_flag_data><slide_flag ObjectGUID="{{E5503F9A-24A8-4095-AA8F-1677C81F27D7}}"/>'
         f'<SimpleBookmark Caption="{caption}" Desc=""/><polygon_data><polygon_points polypointcount="5">'
         '<polygon_point polypointX="47050" polypointY="125347"/>'
         '<polygon_point polypointX="47013" polypointY="126218"/>'
         '<polygon_point polypointX="46439" polypointY="126193"/>'
         '<polygon_point polypointX="46477" polypointY="125322"/>'
         '<polygon_point polypointX="47050" polypointY="125347"/>'
         '</polygon_points></polygon_data></slide_flag_data></data>').encode('utf-8')
    schema=b'<header><slide_flag_data><slide_flag><attributes/></slide_flag></slide_flag_data></header>'
    (side/'Data0022.dat').write_bytes(schema+xml)
    info=SlideInfo((Level(80295,188153),),('Red','Green','Blue','Alpha'),'uint8',
                   0.273809523809524,0.273809523809524,'mirax')
    rows,issues=read_mrxs_caseviewer(path,info)
    assert not issues and len(rows)==1
    roi=rows[0]
    assert roi.legacy_name==caption and roi.legacy_kind=='CaseViewer MRXS polygon'
    assert roi.uid=='e5503f9a24a84095aa8f1677c81f27d7'
    assert roi.legacy_points==((47050.,125347.),(47013.,126218.),(46439.,126193.),(46477.,125322.))
    pts=roi.legacy_points
    area=abs(sum(pts[i][0]*pts[(i+1)%len(pts)][1]-pts[(i+1)%len(pts)][0]*pts[i][1]
                 for i in range(len(pts))))/2*info.pixel_size_x_um**2
    assert area==pytest.approx(37520.0147)
    assert merge_reviewed(rows,rows,info)==rows
