"""Integration smoke: actual pinned engines, public SVS and synthetic native fluorescence.
Run in isolated engine environments; no claim of tissue segmentation accuracy.
"""
import argparse,json
from pathlib import Path
def write(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def prepare(root,svs):
    from bioslide.reader import SyntheticReader
    from bioslide.openslide_reader import OpenSlideReader
    from bioslide.roi import fixed_roi
    from bioslide.analysis_bridge import prepare_handoff,sha256_file
    from dataclasses import replace,asdict
    from bioslide.roi_archive import source_signature
    from bioslide.roi_export import export_batch
    from bioslide.image_layout_bridge import list_bundles,build_project
    from bioslide.overview_export import export_overview
    from bioslide.fluorescence import ChannelStyle
    from bioslide.legacy_annotations import read_caseviewer,merge_reviewed
    from bioslide.roi import overlaps
    root.mkdir()
    source=root/"synthetic-source.tif"
    source.write_bytes(b"synthetic procedural reader fixture, not actual microscopy")
    with SyntheticReader(width=400,height=400) as reader:
        roi=replace(fixed_roi(120,150,128,128,0,"pixels",reader.info),group="SMOKE",label="synthetic native")
        second=replace(fixed_roi(310,310,100,100,0,"pixels",reader.info),group="SMOKE2",label="synthetic second field")
        xml=root/"historical-fixture.xml"
        xml.write_text('<destination><annotations><annotation name="old field" type="rectangle"><p x="5" y="5"/><p x="35" y="5"/><p x="35" y="35"/><p x="5" y="35"/></annotation></annotations></destination>',encoding="utf-8")
        history,issues=read_caseviewer(xml,reader.info)
        assert len(history)==1 and not issues
        rows=merge_reviewed([roi,second],history,reader.info)
        assert merge_reviewed(rows,history,reader.info)==rows
        assert overlaps(fixed_roi(20,20,20,20,0,"pixels",reader.info),rows)
        sig=source_signature(source,reader)
        styles=(ChannelStyle(True,(0,0,255),0,1000),ChannelStyle(True,(0,255,0),0,2000))
        export_batch(reader,[roi,second],root/"native-display",source=source,expected_source=sig,
                     native=True,styles=styles,aliases=["A","B"],scale=True,labels=True)
        build_project(list_bundles(root/"native-display"),root/"native-figure",mode="if",labels=["SMOKE","SMOKE2"])
        export_overview(reader,[roi,second],root/"native-overview",source=source,expected_source=sig,
                        styles=styles,max_side=400,overview_bar=20,detail_bar=5)
        for engine in ("quant-pro","adaptive-lab"):
            prepare_handoff(reader,[roi],root/engine,source=source,engine=engine,mode="native-yx",aliases=["A","B"],expected_source=sig)
        write(root/"synthetic-rois.json",[asdict(x) for x in rows])
    with OpenSlideReader(svs) as reader:
        roi=replace(fixed_roi(864,1068,128,136,0,"pixels",reader.info),group="SMOKE",label="public SVS")
        sig=source_signature(svs,reader)
        prepare_handoff(reader,[roi],root/"svs-quant",source=svs,engine="quant-pro",mode="decoded-rgb8",expected_source=sig)
        export_batch(reader,[roi],root/"svs-display",source=svs,expected_source=sig,native=False,channels=(0,1,2),scale=True,labels=True)
        build_project(list_bundles(root/"svs-display"),root/"svs-figure",mode="ihc")
        export_overview(reader,[roi],root/"svs-overview",source=svs,expected_source=sig,channels=(0,1,2),max_side=1200,overview_bar=200,detail_bar=20)
    write(root/"source-check.json",{"svs":sha256_file(svs),"synthetic":sha256_file(source)})

def quant(root):
    from bioimage_quant.bioslide_receive import load_handoff,make_job
    from bioimage_quant.assay_runner import run_job
    from bioimage_quant.assay_dialog import DEFAULTS
    import copy
    for name,assay in (("quant-pro","probe_intensity"),("svs-quant","ihc")):
        d=load_handoff(root/name,"quant-pro")
        settings=copy.deepcopy(DEFAULTS[assay])
        if assay=="probe_intensity":settings["threshold"]=500
        job=make_job(d,assay,[0],["SMOKE"],["fixture1"],settings)
        records,failures=run_job(job,root/(name+"-result"))
        if failures or len(records)!=1:raise RuntimeError(str(failures))

def adaptive(root):
    from bioslide_receive import load_handoff,select_planes
    from native_fluorescence import run_native,verify_native
    d=load_handoff(root/"adaptive-lab","adaptive-lab")
    rows=[dict(A=x[0]) for x in select_planes(d,[0])]
    settings=dict(channels={"A":dict(name="A",threshold=500,background=0,min_area=1)},droplets=None,registered=False)
    result,metrics=run_native(rows,settings,root)
    if len(metrics)!=1 or metrics[0]["status"]!="OK":raise RuntimeError(str(metrics))
    verify_native(result,rows)
    write(root/"adaptive-result-path.json",{"path":str(result)})

def verify(root,svs):
    from bioslide.reader import SyntheticReader
    from bioslide.openslide_reader import OpenSlideReader
    from bioslide.roi import ROI
    from bioslide.analysis_results import import_results,load_mask
    from bioslide.analysis_bridge import sha256_file
    from bioslide.result_registry import receipt,recheck
    def run(name,reader,source,result):
        h=root/name
        rois=[ROI(**f["roi"]) for f in read(h/"handoff.json")["fields"]]
        rows=import_results(h,result,source,reader,rois)
        assert len(rows)==1
        assert rows[0].metrics
        assert rows[0].masks
        for key in rows[0].masks:assert load_mask(rows[0],key).shape[:2]==(rois[0].height,rois[0].width)
        ref=receipt(h,result,rows)
        assert recheck([ref],source,reader,rois)==(rows,[])
        # Validate a real output reference through the same project serializer.
        # The synthetic source has a .tif name and only the reader supplies its pixels.
        from bioslide.project_archive import save_project,load_project,restore_entry
        from bioslide.roi_archive import encode_archive
        all_rois=([ROI(**r) for r in read(root/"synthetic-rois.json")] if name!="svs-quant" else rois)
        from bioslide.measurements import Measurement,encode,decode,metrics
        measured=Measurement("line",((rois[0].cx-10,rois[0].cy),(rois[0].cx+10,rois[0].cy)),group=rois[0].group)
        entry={"path":str(Path(source).resolve()),"archive":encode_archive(source,reader,all_rois),
               "view":None,"recipe":None,"result_receipts":[ref],"measurements":encode([measured],reader.info)}
        project=root/(name+".bioslide")
        save_project(project,[entry])
        saved=load_project(project)[0]
        restored,_,_=restore_entry(saved,source,reader,[])
        assert restored==all_rois
        assert decode(saved["measurements"],reader.info)==[measured]
        assert metrics(measured,reader.info)["length_px"]==20
        assert recheck(saved["result_receipts"],source,reader,restored)==(rows,[])
        return {"engine":rows[0].engine,"algorithm":rows[0].algorithm,"field_id":rows[0].field_id,"mask_names":list(rows[0].masks)}
    source=root/"synthetic-source.tif"
    with SyntheticReader(width=400,height=400) as reader:
        q=run("quant-pro",reader,source,root/"quant-pro-result")
        a=run("adaptive-lab",reader,source,Path(read(root/"adaptive-result-path.json")["path"]))
        assert q["field_id"]==a["field_id"]
    with OpenSlideReader(svs) as reader:s=run("svs-quant",reader,svs,root/"svs-quant-result")
    import numpy as np,tifffile
    def manifest(folder):
        batch=read(root/folder/"batch_manifest.json")
        return root/folder/batch["records"][0]["manifest"]
    native=manifest("native-display");bright=manifest("svs-display")
    nm,bm=read(native),read(bright)
    qh=read(root/"quant-pro"/"handoff.json")
    ah=read(root/"adaptive-lab"/"handoff.json")
    sh=read(root/"svs-quant"/"handoff.json")
    assert nm["roi"]==qh["fields"][0]["roi"]==ah["fields"][0]["roi"]
    assert bm["roi"]==sh["fields"][0]["roi"]
    assert nm["source_signature"]==qh["source"]==ah["source"]
    assert bm["source_signature"]==sh["source"]
    for i,(qf,af) in enumerate(zip(qh["fields"][0]["files"],ah["fields"][0]["files"]),1):
        raw=tifffile.imread(native.parent/f"raw_C{i:02d}.tif")
        np.testing.assert_array_equal(raw,tifffile.imread(root/"quant-pro"/qf["path"]))
        np.testing.assert_array_equal(raw,tifffile.imread(root/"adaptive-lab"/af["path"]))
    for folder,uid in (("native-figure",q["field_id"]),("svs-figure",s["field_id"])):
        meta=read(root/folder/"bioslide-sources.json")
        assert uid in {x["roi"]["uid"] for x in meta["sources"]}
    for folder,uid in (("native-overview",q["field_id"]),("svs-overview",s["field_id"])):
        meta=read(root/folder/"bioslide-sources.json")
        assert meta["items"][0]["boxes"][0]["roi_uid"]==uid
        assert meta["items"][1]["roi"]["uid"]==uid
        assert meta["items"][0]["scale_bar"] and meta["items"][1]["scale_bar"]
    hashes=read(root/"source-check.json")
    assert hashes=={"svs":sha256_file(svs),"synthetic":sha256_file(source)}
    write(root/"integration-report.json",{"scope":"actual engine file workflow smoke, not accuracy validation","synthetic_native":[q,a],"public_svs_brightfield":s,"source_unchanged":True,"same_roi_across_engines_and_figure":True,"historical_protection_and_measurement_roundtrip":True})
    print((root/"integration-report.json").read_text(encoding="utf-8"))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("phase",choices=("prepare","quant","adaptive","verify"))
    p.add_argument("root",type=Path)
    p.add_argument("--svs",type=Path)
    args=p.parse_args()
    root=args.root.resolve()
    if args.phase in ("prepare","verify"):
        if args.svs is None:raise ValueError("--svs required")
        globals()[args.phase](root,args.svs.resolve())
    else:globals()[args.phase](root)
