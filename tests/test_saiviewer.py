import json
import hashlib
from dataclasses import replace

from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.saiviewer import locate_sidecar,read_tracepoints,write_new_rois,merge_reviewed

def _case(tmp_path,width=300,height=220):
    slide=tmp_path/"sample.svs";slide.write_bytes(b"fixture")
    folder=tmp_path/"SaiviewerSetting";folder.mkdir()
    image_id=hashlib.md5(b"fixture").hexdigest()
    setting={"filename":"sample","path":str(slide),"md5":image_id,
             "imageSize":{"x":width,"y":height}}
    (folder/f"{image_id}-setting.json").write_text(json.dumps(setting),encoding="utf-8")
    shape={"type":"polygon","id":4,"Cname":"old ROI","name":"old ROI",
           "points":[{"x":10,"y":20},{"x":50,"y":20},{"x":50,"y":70},{"x":10,"y":70}]}
    points=folder/f"{image_id}-tracePoints.json"
    points.write_text(json.dumps([shape]),encoding="utf-8")
    return slide,points,shape

def test_tracepoint_import_and_append_sync_is_idempotent(tmp_path):
    slide,points,original=_case(tmp_path)
    with SyntheticReader(width=300,height=220) as reader:
        rows,issues,sidecar,_=read_tracepoints(slide,reader.info)
        assert not issues and len(rows)==1
        assert rows[0].legacy_kind=="SaiViewer polygon"
        assert rows[0].legacy_points[0]==(10.,20.)
        new=replace(fixed_roi(150,110,30,20,0,"pixels",reader.info),group="IF",note="keep this note")
        report=write_new_rois(slide,reader.info,[rows[0],new],confirmed=True)
        assert len(report["added_ids"])==1
        saved=json.loads(points.read_text(encoding="utf-8"))
        assert len(saved)==2 and saved[0]==original and saved[1]["id"]==5
        assert list(points.parent.glob(points.name+".bioslide-backup-*"))
        imported,issues,_,_=read_tracepoints(slide,reader.info)
        assert not issues and len(imported)==2
        imported_new=next(row for row in imported if row.exchange_uid)
        assert imported_new.exchange_uid==new.uid
        assert (imported_new.group,imported_new.note)==(new.group,new.note)
        again=write_new_rois(slide,reader.info,[rows[0],new],confirmed=True)
        assert again["added_ids"]==[]
        assert len(json.loads(points.read_text(encoding="utf-8")))==2

def test_external_geometry_edit_is_reported_and_preserved(tmp_path):
    slide,points,_=_case(tmp_path)
    with SyntheticReader(width=300,height=220) as reader:
        new=fixed_roi(150,110,30,20,0,"pixels",reader.info)
        write_new_rois(slide,reader.info,[new],confirmed=True)
        data=json.loads(points.read_text(encoding="utf-8"))
        data[-1]["points"][0]["x"]+=2
        points.write_text(json.dumps(data),encoding="utf-8")
        changed=points.read_bytes()
        try:write_new_rois(slide,reader.info,[new],confirmed=True)
        except ValueError as exc:assert "changed" in str(exc)
        else:assert False
        assert points.read_bytes()==changed

def test_sai_viewer_move_and_rename_updates_the_same_bioslide_roi(tmp_path):
    slide,points,_=_case(tmp_path)
    with SyntheticReader(width=300,height=220) as reader:
        old,issues,_,_=read_tracepoints(slide,reader.info)
        new=fixed_roi(150,110,30,20,0,"pixels",reader.info)
        write_new_rois(slide,reader.info,[*old,new],confirmed=True)
        before,issues,_,_=read_tracepoints(slide,reader.info)
        assert not issues and next(r for r in before if r.exchange_uid).exchange_uid==new.uid
        old_vendor_uid=next(r for r in before if r.exchange_uid).uid
        data=json.loads(points.read_text(encoding="utf-8"))
        shape=next(x for x in data if x.get("id")==5)
        for point in shape["points"]:point["x"]+=8
        shape["oldpoints"]=shape["points"]
        shape["Cname"]="renamed in SaiViewer";shape["name"]="renamed in SaiViewer"
        points.write_text(json.dumps(data),encoding="utf-8")
        changed,issues,_,_=read_tracepoints(slide,reader.info)
        assert not issues
        merged=merge_reviewed(before,changed,reader.info)
        assert len(merged)==len(before)
        updated=next(r for r in merged if r.uid==old_vendor_uid)
        assert updated.label=="renamed in SaiViewer"
        assert updated.cx==new.cx+8

def test_tracepoint_write_refuses_unconfirmed_and_dimension_mismatch(tmp_path):
    slide,_,_=_case(tmp_path)
    with SyntheticReader(width=300,height=220) as reader:
        try:write_new_rois(slide,reader.info,[],confirmed=False)
        except ValueError as exc:assert "closed" in str(exc)
        else:assert False
    with SyntheticReader(width=301,height=220) as reader:
        try:read_tracepoints(slide,reader.info)
        except ValueError as exc:assert "dimensions" in str(exc)
        else:assert False
    slide.write_bytes(b"different slide content")
    with SyntheticReader(width=300,height=220) as reader:
        try:read_tracepoints(slide,reader.info)
        except ValueError as exc:assert "fingerprint" in str(exc)
        else:assert False
