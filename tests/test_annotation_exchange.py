import json
import shutil
import pytest
from dataclasses import replace
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi,overlaps
from bioslide.annotation_exchange import export_geojson,read_geojson,export_portable,read_portable,merge_portable
from bioslide.legacy_annotations import merge_reviewed

def test_geojson_roundtrip(tmp_path):
    with SyntheticReader(width=200,height=200) as reader:
        r=replace(fixed_roi(100,100,60,40,37,"pixels",reader.info),group="Control",label="肺泡",note="SFTPC")
        path=tmp_path/"slide.geojson"
        export_geojson(path,reader,[r])
        data=json.loads(path.read_text(encoding="utf-8"))
        assert data["features"][0]["properties"]["classification"]["name"]=="Control"
        rows,issues=read_geojson(path,reader.info)
        assert not issues and len(rows)==1
        assert rows[0].legacy_points==r.corners()
        assert rows[0].label=="肺泡" and rows[0].note=="SFTPC"
        assert overlaps(r,rows)
        assert merge_reviewed(rows,rows,reader.info)==rows
        with pytest.raises(FileExistsError):
            export_geojson(path,reader,[r])
        data["features"][0]["geometry"]["type"]="MultiPolygon"
        path2=tmp_path/"unsupported.geojson"
        path2.write_text(json.dumps(data))
        rows,issues=read_geojson(path2,reader.info)
        assert not rows and issues

def test_portable_copy_and_conflict(tmp_path):
    p=tmp_path/"source.tif"
    p.write_bytes(b"same bytes")
    target=tmp_path/"copied.tif"
    shutil.copyfile(p,target)
    with SyntheticReader(width=200,height=200) as reader:
        r=replace(fixed_roi(100,100,40,40,37,"pixels",reader.info),group="Model",note="已导出",export_count=2)
        f=tmp_path/"backup.bioslide-rois.json"
        export_portable(f,p,reader,[r])
        rows,name=read_portable(f,target,reader)
        assert rows==[r] and name=="source.tif"
        assert merge_portable([r],rows,reader.info)==[r]
        with pytest.raises(ValueError):
            merge_portable([replace(r,note="changed")],rows,reader.info)
        target.write_bytes(b"different size")
        with pytest.raises(ValueError):
            read_portable(f,target,reader)


def test_exchange_identity_dedup_and_conflict(tmp_path):
    with SyntheticReader(width=200,height=200) as reader:
        r=replace(fixed_roi(100,100,40,30,37,"pixels",reader.info),group="Control",label="CA1",note="备注")
        path=tmp_path/"exchange.geojson"
        export_geojson(path,reader,[r])
        rows,issues=read_geojson(path,reader.info)
        assert not issues and rows[0].exchange_uid==r.uid
        assert merge_reviewed([r],rows,reader.info)==[r]
        data=json.loads(path.read_text(encoding="utf-8"))
        data["features"][0]["properties"]["bioslide_note"]="修改"
        other=tmp_path/"edited.geojson"
        other.write_text(json.dumps(data),encoding="utf-8")
        rows,issues=read_geojson(other,reader.info)
        assert not issues
        with pytest.raises(ValueError,match="属性冲突"):
            merge_reviewed([r],rows,reader.info)
