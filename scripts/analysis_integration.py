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
    from dataclasses import replace
    root.mkdir()
    source=root/"synthetic-source.tif"
    source.write_bytes(b"synthetic procedural reader fixture, not actual microscopy")
    with SyntheticReader(width=400,height=400) as reader:
        roi=replace(fixed_roi(120,150,128,128,0,"pixels",reader.info),group="SMOKE",label="synthetic native")
        for engine in ("quant-pro","adaptive-lab"):
            prepare_handoff(reader,[roi],root/engine,source=source,engine=engine,mode="native-yx",aliases=["A","B"])
    with OpenSlideReader(svs) as reader:
        roi=replace(fixed_roi(864,1068,128,136,0,"pixels",reader.info),group="SMOKE",label="public SVS")
        prepare_handoff(reader,[roi],root/"svs-quant",source=svs,engine="quant-pro",mode="decoded-rgb8")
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
        entry={"path":str(Path(source).resolve()),"archive":encode_archive(source,reader,rois),
               "view":None,"recipe":None,"result_receipts":[ref]}
        project=root/(name+".bioslide")
        save_project(project,[entry])
        saved=load_project(project)[0]
        restored,_,_=restore_entry(saved,source,reader,[])
        assert restored==rois
        assert recheck(saved["result_receipts"],source,reader,restored)==(rows,[])
        return {"engine":rows[0].engine,"algorithm":rows[0].algorithm,"field_id":rows[0].field_id,"mask_names":list(rows[0].masks)}
    source=root/"synthetic-source.tif"
    with SyntheticReader(width=400,height=400) as reader:
        q=run("quant-pro",reader,source,root/"quant-pro-result")
        a=run("adaptive-lab",reader,source,Path(read(root/"adaptive-result-path.json")["path"]))
        assert q["field_id"]==a["field_id"]
    with OpenSlideReader(svs) as reader:s=run("svs-quant",reader,svs,root/"svs-quant-result")
    hashes=read(root/"source-check.json")
    assert hashes=={"svs":sha256_file(svs),"synthetic":sha256_file(source)}
    write(root/"integration-report.json",{"scope":"actual engine file workflow smoke, not accuracy validation","synthetic_native":[q,a],"public_svs_brightfield":s,"source_unchanged":True})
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
