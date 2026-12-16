import json
import struct
from dataclasses import asdict
from types import SimpleNamespace
import pytest
from bioslide import olyvia
from bioslide.reader import SlideInfo, Level
from bioslide.legacy_annotations import merge_reviewed
from bioslide.roi import overlaps


def volume(entries):
    data=bytearray(struct.pack('<HHIQII',24,21321,1,24,len(entries),0))
    for i,(tag,index,typ,payload,ext) in enumerate(entries):
        ft=typ | (0x10000000 if ext else 0) | (0x8000000 if index is not None else 0)
        size=len(payload)
        start=len(data)
        data.extend(struct.pack('<IiII',ft,tag,0,size))
        if index is not None:data.extend(struct.pack('<i',index))
        data.extend(payload)
        if i<len(entries)-1:struct.pack_into('<I',data,start+8,len(data))
    return bytes(data)


def leaf(tag,typ,payload,index=None):return tag,index,typ,payload,False
def group(tag,items,index=None):return tag,index,1,volume(items),True
def pair(tag,x,y):return leaf(tag,260,struct.pack('<dd',x,y))


def fixture(tmp_path,kind='xv.freepoly.meas',shift=0,padding=0):
    # Document (100,200) um, pixels 2 um; stack (110,220) um,
    # pixels 1 um. Document points (10,20) -> local (10,20).
    points=[(10+shift,20),(20+shift,20),(20+shift,30),(10+shift,30)]
    xml=('<?xml version="1.0" encoding="UTF-16"?><siXML><Holder><PropertySet>'
         '<Property Key="measure:ObjectVersion"><int>5</int></Property>'
         '<Property Key="measure:ObjectList"><Component><PropertySet>'
         '<Property Key="measure:ShapeClass"><wstring>'+kind+'</wstring></Property>'
         '<Property Key="measure:ObjectCreationID"><int>1</int></Property>'
         '<Property Key="measure:ObjectKeyFrameDimension"><int>-1</int></Property>'
         '<Property Key="measure:ObjectName"><wstring>old ROI</wstring></Property>'
         '<Property Key="measure:ShapePoints">'+''.join(
             f'<Component><CdVec2><double>{x}</double><double>{y}</double></CdVec2></Component>' for x,y in points)+
         '</Property><Property Key="measure:ShapeProps"><PropertySet><Property ID="327680">'
         '<CdVec2><double>10</double><double>20</double></CdVec2></Property></PropertySet></Property>'
         '</PropertySet></Component></Property></PropertySet></Holder>'+(' '*padding)+'</siXML>').encode('utf-16le')
    channel=group(2008,[pair(2003,100,600),leaf(2005,10,struct.pack('<d',1.2))],0)
    stack=group(2001,[leaf(2027,5,struct.pack('<i',0)),
        group(2002,[group(2018,[leaf(2053,259,struct.pack('<iiii',0,0,100,100))])],0),
        group(2002,[leaf(2024,2,xml,0)],2),
        group(2005,[pair(2018,110,220),pair(2019,1,1),leaf(2030,8192,'tissue'.encode('utf-16le'))]),
        group(2007,[channel],0)],10002)
    doc=group(2011,[group(2012,[group(2013,[pair(20006,100,200),pair(20007,2,2)],0)],0)],0)
    raw=b'II*\0'+b'\0'*4+volume([group(2000,[stack,doc],0)])
    path=tmp_path/'sample.vsi';path.write_bytes(raw)
    companion=tmp_path/'_sample_'/'frame.ets'
    companion.parent.mkdir(exist_ok=True)
    if not companion.exists():companion.write_bytes(b'pixels')
    reader=SimpleNamespace(info=SlideInfo((Level(100,100),),('DAPI',),'uint16',1,1),
        scene_name='tissue',series=2,z=0,t=0,used_files=(str(path),str(companion)))
    return path,reader


def test_calibrated_history_and_repeat_protection(tmp_path):
    path,reader=fixture(tmp_path)
    before=path.read_bytes()
    rows,issues=olyvia.history(path,reader)
    assert not issues and len(rows)==1
    assert rows[0].legacy_points==((10,20),(30,20),(30,40),(10,40))
    assert overlaps(rows[0],rows)
    assert len(merge_reviewed(rows,olyvia.history(path,reader)[0],reader.info))==1
    assert path.read_bytes()==before
    styles=olyvia.display_styles(path,reader)
    assert (styles[0].low,styles[0].high,styles[0].gamma)==(100,600,1.2)


def test_changed_or_deleted_marks_do_not_remove_old_protection(tmp_path):
    path,reader=fixture(tmp_path)
    old=olyvia.history(path,reader)[0]
    path,reader=fixture(tmp_path,shift=3)
    new=olyvia.history(path,reader)[0]
    merged=merge_reviewed(old,new,reader.info)
    assert len(merged)==2 and overlaps(old[0],merged)
    assert merge_reviewed(merged,[],reader.info)==merged


def test_unknown_geometry_and_wrong_scene_are_not_silent(tmp_path):
    path,reader=fixture(tmp_path,kind='xv.ellipse.meas')
    rows,issues=olyvia.history(path,reader)
    assert not rows and issues
    reader.scene_name='other tissue'
    with pytest.raises(ValueError,match='唯一匹配'):olyvia.history(path,reader)


def test_recovery_allows_annotation_changes_but_rejects_changed_pixels(tmp_path):
    path,reader=fixture(tmp_path)
    rows=olyvia.history(path,reader)[0]
    identity=olyvia.pixel_identity(path,reader)
    snapshot=json.loads(json.dumps({'identity':identity,'rois':[asdict(r) for r in rows]}))
    path,reader=fixture(tmp_path,shift=1)
    assert olyvia.recover(snapshot,olyvia.pixel_identity(path,reader),reader.info)==rows
    (tmp_path/'_sample_'/'frame.ets').write_bytes(b'new pixels')
    with pytest.raises(ValueError,match='配套文件'):olyvia.recover(snapshot,olyvia.pixel_identity(path,reader),reader.info)


def test_malformed_and_cross_plane_data_rejected(tmp_path):
    path,reader=fixture(tmp_path)
    reader.z=1
    with pytest.raises(ValueError,match='Z=0'):olyvia.history(path,reader)
    path.write_bytes(b'II*\0'+b'\0'*100)
    with pytest.raises(ValueError):olyvia.load(path,reader)
