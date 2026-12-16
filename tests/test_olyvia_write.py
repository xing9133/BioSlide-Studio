from dataclasses import replace
import json
from pathlib import Path
import pytest
from test_olyvia import fixture
from bioslide import olyvia, olyvia_write
from bioslide.roi import ROI,overlaps
from bioslide.legacy_annotations import same_vertices


def test_copy_roundtrip_preserves_old_marks_and_metadata(tmp_path):
    path,reader=fixture(tmp_path,padding=12000)
    before=path.read_bytes()
    old=olyvia.history(path,reader)[0]
    roi=ROI(70,70,15,12,17,label='中文标记',group='实验组',note='原始备注')
    output,report=olyvia_write.export_copy(path,reader,[roi],tmp_path/'copy')
    assert path.read_bytes()==before and output.stat().st_size==len(before)
    rows,issues=olyvia.history(output,reader)
    assert not issues and len(rows)==2
    assert rows[0].legacy_points==old[0].legacy_points
    returned=rows[1]
    assert returned.exchange_uid==roi.uid and same_vertices(returned,roi,tol=2)
    assert (returned.label,returned.group,returned.note)==(roi.label,roi.group,roi.note)
    assert (tmp_path/'copy'/'_sample_'/'frame.ets').read_bytes()==b'pixels'
    assert report['inserted']==[roi.uid] and not report['updated']
    baselines=olyvia.sync_rows(output,olyvia.load(output,reader),reader)
    merged,conflicts=olyvia_write.merge_import([roi],rows,reader.info,baselines)
    assert not conflicts and len(merged)==2
    assert sum(r.uid==roi.uid for r in merged)==1


def test_reexport_updates_same_identity_without_duplicates(tmp_path):
    path,reader=fixture(tmp_path,padding=15000)
    roi=ROI(70,70,10,10,label='one')
    first,report=olyvia_write.export_copy(path,reader,[roi],tmp_path/'first')
    moved=replace(roi,cx=75)
    second,report=olyvia_write.export_copy(first,reader,[moved],tmp_path/'second')
    rows,issues=olyvia.history(second,reader)
    assert not issues and len(rows)==2
    assert not report['inserted'] and report['updated']==[roi.uid]
    assert same_vertices(rows[1],moved,tol=2)
    merged,conflicts=olyvia_write.merge_import([roi],rows,reader.info)
    assert conflicts==0 and len(merged)==2
    assert sum(r.uid==roi.uid for r in merged)==1
    assert same_vertices(next(r for r in merged if r.uid==roi.uid),moved,tol=2)
    again,conflicts=olyvia_write.merge_import(merged,rows,reader.info)
    assert len(again)==len(merged)


def test_insufficient_storage_never_changes_source_or_publishes(tmp_path):
    path,reader=fixture(tmp_path)
    raw=path.read_bytes()
    with pytest.raises(ValueError,match='空间不足'):
        olyvia_write.export_copy(path,reader,[ROI(70,70,10,10)],tmp_path/'output')
    assert path.read_bytes()==raw and not (tmp_path/'output').exists()


def test_output_collision_and_missing_sync_metadata_are_explicit(tmp_path):
    path,reader=fixture(tmp_path,padding=12000)
    output,report=olyvia_write.export_copy(path,reader,[ROI(70,70,10,10)],tmp_path/'output')
    with pytest.raises(FileExistsError):
        olyvia_write.export_copy(path,reader,[ROI(70,70,10,10)],tmp_path/'output')
    Path(str(output)+'.bioslide-sync.json').unlink()
    rows,issues=olyvia.history(output,reader)
    assert len(rows)==2 and issues


def test_cancelled_export_does_not_publish(tmp_path):
    from threading import Event
    path,reader=fixture(tmp_path,padding=12000)
    cancel=Event();cancel.set()
    with pytest.raises(ValueError,match='取消'):
        olyvia_write.export_copy(path,reader,[ROI(70,70,10,10)],tmp_path/'output',cancel=cancel)
    assert not (tmp_path/'output').exists()


def test_direct_save_backup_and_repeat_no_change(tmp_path):
    import hashlib
    path,reader=fixture(tmp_path,padding=12000)
    original=path.read_bytes()
    pixel=tmp_path/'_sample_'/'frame.ets'
    before=(pixel.read_bytes(),pixel.stat().st_mtime_ns)
    roi=ROI(70,70,10,10,label='直接保存')
    releases=[]
    report=olyvia_write.save_current(path,reader,[roi],expected_sha256=hashlib.sha256(original).hexdigest(),release_reader=lambda:releases.append(True))
    assert not report['unchanged'] and releases==[True]
    assert (Path(report['backup'])/path.name).read_bytes()==original
    assert (pixel.read_bytes(),pixel.stat().st_mtime_ns)==before
    rows,issues=olyvia.history(path,reader)
    assert not issues and len(rows)==2 and rows[1].exchange_uid==roi.uid
    timestamp=path.stat().st_mtime_ns
    again=olyvia_write.save_current(path,reader,[roi],release_reader=lambda:releases.append(True))
    assert again['unchanged'] and again['backup'] is None
    assert releases==[True] and path.stat().st_mtime_ns==timestamp
    assert not Path(str(path)+'.bioslide-save.lock').exists()


def test_direct_save_failure_rolls_back_vsi_and_sidecar(tmp_path,monkeypatch):
    path,reader=fixture(tmp_path,padding=15000)
    roi=ROI(70,70,10,10)
    olyvia_write.save_current(path,reader,[roi])
    sidecar=Path(str(path)+'.bioslide-sync.json')
    before=(path.read_bytes(),sidecar.read_bytes(),path.stat().st_mtime_ns)
    real_replace=olyvia_write.os.replace
    failures=[]
    def fail_once(src,dst):
        if Path(dst)==sidecar and not failures:
            failures.append(True)
            raise PermissionError('simulated sidecar write failure')
        return real_replace(src,dst)
    monkeypatch.setattr(olyvia_write.os,'replace',fail_once)
    with pytest.raises(RuntimeError,match='已恢复原标注'):
        olyvia_write.save_current(path,reader,[replace(roi,cx=75)])
    assert (path.read_bytes(),sidecar.read_bytes(),path.stat().st_mtime_ns)==before
    assert not Path(str(path)+'.bioslide-save.lock').exists()
    journals=list((tmp_path/(path.name+'.bioslide-backups')).glob('*/save-record.json'))
    assert any(json.loads(p.read_text())['state']=='rolled_back' for p in journals)


def test_direct_save_refuses_stale_file_and_late_external_change(tmp_path):
    import hashlib
    path,reader=fixture(tmp_path,padding=12000)
    roi=ROI(70,70,10,10)
    original=path.read_bytes()
    with pytest.raises(ValueError,match='外部修改'):
        olyvia_write.save_current(path,reader,[roi],expected_sha256='0'*64)
    assert path.read_bytes()==original
    external=original+b'foreign update'
    with pytest.raises(ValueError,match='外部修改'):
        olyvia_write.save_current(path,reader,[roi],release_reader=lambda:path.write_bytes(external))
    assert path.read_bytes()==external
    assert not Path(str(path)+'.bioslide-save.lock').exists()


def test_direct_save_refuses_another_save_lock(tmp_path):
    path,reader=fixture(tmp_path,padding=12000)
    lock=Path(str(path)+'.bioslide-save.lock');lock.write_text('another process')
    with pytest.raises(ValueError,match='另一个保存'):
        olyvia_write.save_current(path,reader,[ROI(70,70,10,10)])
    assert lock.read_text()=='another process'


@pytest.mark.skipif(__import__('os').name!='nt',reason='Windows file-sharing semantics')
def test_direct_save_rejects_occupied_file(tmp_path):
    path,reader=fixture(tmp_path,padding=12000)
    original=path.read_bytes()
    with path.open('rb'):
        with pytest.raises(PermissionError,match='关闭 OlyVIA'):
            olyvia_write.save_current(path,reader,[ROI(70,70,10,10)])
    assert path.read_bytes()==original
