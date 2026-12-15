import json
import threading
import numpy as np
import pytest
import tifffile
from PIL import Image
from bioslide.reader import SyntheticReader,Region
from bioslide.roi import fixed_roi
from bioslide.roi_export import export_bundle,output_plane
from bioslide.fluorescence import default_styles

def test_exact_streaming_and_display(tmp_path):
    with SyntheticReader(width=1000,height=800) as r:
        roi=fixed_roi(400,400,301,277,0,"pixels",r.info)
        dest=tmp_path/"bundle"
        m=export_bundle(r,roi,dest,styles=default_styles(r.info.channels,r.info.dtype),bigtiff=True)
        expected=r.read_region(Region(0,250,262,301,277),[0])[0]
        with tifffile.TiffFile(dest/"raw_C01.tif") as f:
            assert f.is_bigtiff
            np.testing.assert_array_equal(f.asarray(),expected)
        assert Image.open(dest/"display_Merge.png").size==(301,277)
        assert m["resampling"]=="none"
        assert json.loads((dest/"manifest.json").read_text())["source_dtype"]=="uint16"
        with pytest.raises(FileExistsError):
            export_bundle(r,roi,dest)

def test_rotated_and_cancel(tmp_path):
    with SyntheticReader(width=100,height=100) as r:
        roi=fixed_roi(50,50,20,10,30,"pixels",r.info)
        a=output_plane(r,roi,0,0,0,20,10)
        assert a.shape==(10,20)
        assert a.dtype==np.uint16
        with pytest.raises(ValueError):
            export_bundle(r,roi,tmp_path/"bad")
        m=export_bundle(r,roi,tmp_path/"rot",native=False,display=True,fmt="jpeg")
        assert m["resampling"]=="nearest_neighbor_pixel_centers"
        assert not list((tmp_path/"rot").glob("raw*"))
        cancel=threading.Event()
        cancel.set()
        with pytest.raises(RuntimeError):
            export_bundle(r,roi,tmp_path/"cancel",native=False,cancel=cancel)
        assert not (tmp_path/"cancel").exists()
        assert not list(tmp_path.glob(".bioslide-*"))


def test_batch_and_aliases(tmp_path):
    from bioslide.roi_export import export_batch
    from dataclasses import replace
    with SyntheticReader(width=400,height=400) as r:
        a=replace(fixed_roi(80,80,80,80,0,"pixels",r.info),group="Control",label="肺泡")
        b=fixed_roi(240,240,80,80,0,"pixels",r.info)
        target=tmp_path/"batch"
        events=[]
        result=export_batch(r,[a,b],target,aliases=("DAPI","SFTPC"),progress=lambda x,y:events.append((x,y)))
        assert events==[(1,2),(2,2)]
        assert result["roi_count"]==2
        record=result["records"][0]
        m=json.loads((target/record["manifest"]).read_text(encoding="utf-8"))
        assert m["channels"]==list(r.info.channels) and m["channel_aliases"]==["DAPI","SFTPC"]
        assert m["files"][0]["alias"]=="DAPI"
        assert next(f for f in m["files"] if f["file"]=="display_C02.png")["requested_label"]=="SFTPC"
        np.testing.assert_array_equal(tifffile.imread(target/record["folder"]/"raw_C01.tif"),r.read_region(Region(0,40,40,80,80),[0])[0])
        with pytest.raises(FileExistsError):
            export_batch(r,[a,b],target)
        with pytest.raises(ValueError):
            export_batch(r,[a,replace(b,legacy_source="old")],tmp_path/"historical")
        cancel=threading.Event()
        with pytest.raises(RuntimeError):
            export_batch(r,[a,b],tmp_path/"cancelled",cancel=cancel,progress=lambda x,y:cancel.set())
        assert not (tmp_path/"cancelled").exists()
        assert not list(tmp_path.glob(".bioslide-*"))

def test_alias_validation(tmp_path):
    from bioslide.roi_export import channel_aliases
    with SyntheticReader(width=100,height=100) as r:
        assert channel_aliases(r.info,["DAPI","CD68"])==("DAPI","CD68")
        for invalid in (["DAPI"],["DAPI","dapi"],["","FITC"],["中文","CD68"]):
            with pytest.raises(ValueError):
                channel_aliases(r.info,invalid)


def test_source_mutation_never_publishes(tmp_path):
    from bioslide.roi_archive import source_signature
    from bioslide.roi_export import export_batch
    from bioslide.analysis_bridge import prepare_handoff
    p=tmp_path/"source.tif";p.write_bytes(b"original")
    class Mutating(SyntheticReader):
        def _read_region(self,region,channels):
            p.write_bytes(b"changed longer")
            return super()._read_region(region,channels)
    with Mutating(width=100,height=100) as r:
        roi=fixed_roi(50,50,40,40,0,"pixels",r.info)
        for mode in ("single","batch","handoff"):
            p.write_bytes(b"original")
            sig=source_signature(p,r);dst=tmp_path/mode
            with pytest.raises(ValueError,match="身份已变化"):
                if mode=="single":export_bundle(r,roi,dst,source=p,expected_source=sig)
                elif mode=="batch":export_batch(r,[roi],dst,source=p,expected_source=sig)
                else:prepare_handoff(r,[roi],dst,source=p,engine="quant-pro",mode="native-yx")
            assert not dst.exists()
        assert not list(tmp_path.glob(".bioslide-*"))

def test_display_hash_detects_valid_modified_png(tmp_path):
    from bioslide.image_layout_bridge import build_project
    with SyntheticReader(width=200,height=200) as r:
        roi=fixed_roi(100,100,80,80,0,"pixels",r.info)
        dst=tmp_path/"export"
        m=export_bundle(r,roi,dst,source="fixture.tif",native=False,styles=default_styles(r.info.channels,r.info.dtype))
        assert all(len(f["sha256"])==64 for f in m["files"])
        build_project([dst/"manifest.json"],tmp_path/"good",mode="if")
        Image.new("RGB",(80,80),"white").save(dst/"display_C01.png")
        with pytest.raises(ValueError,match="SHA256"):
            build_project([dst/"manifest.json"],tmp_path/"bad",mode="if")
        assert not (tmp_path/"bad").exists()


def test_display_preview_matches_png(tmp_path):
    from bioslide.roi_export import preview_display
    from dataclasses import replace
    with SyntheticReader(width=512,height=512) as r:
        styles=default_styles(r.info.channels,r.info.dtype)
        styles=(replace(styles[0],low=1000,high=35000,gamma=1.5),styles[1])
        roi=fixed_roi(240,240,180,140,25,"pixels",r.info)
        opts=dict(styles=styles,aliases=("DAPI","IBA1"),scale=True,labels=True)
        preview,bar=preview_display(r,roi,"Merge",**opts)
        dest=tmp_path/"export"
        assert not dest.exists() and roi.export_count==0
        manifest=export_bundle(r,roi,dest,native=False,**opts)
        np.testing.assert_array_equal(np.asarray(preview),np.asarray(Image.open(dest/"display_Merge.png")))
        assert next(f for f in manifest["files"] if f["file"]=="display_Merge.png")["scale_bar"]==bar
