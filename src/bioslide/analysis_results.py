"""Read-only return of existing analysis results; no calculation or review approval."""
from pathlib import Path
import csv
import json
from dataclasses import dataclass
import numpy as np
import tifffile
from PIL import Image
from .analysis_bridge import verify_handoff,sha256_file
from .roi_archive import source_signature

LIMIT=32*1024*1024
MASK_NAMES={"labels.tif","positive_labels.tif","channel_a_mask.tif","channel_b_mask.tif",
            "iba1_mask.tif","cd68_mask.tif","triple_overlap_mask.tif","soma_labels.tif",
            "skeleton_labels.tif","cell_labels.tif","A-mask.png","B-mask.png","C-mask.png"}
def read_json(p):
    with Path(p).open("rb") as f:raw=f.read(LIMIT+1)
    if len(raw)>LIMIT:raise ValueError("结果清单过大")
    return json.loads(raw)

def checked(root,name,sha=None):
    root=Path(root).resolve()
    if not isinstance(name,str) or Path(name).is_absolute() or len(name)>300:
        raise ValueError("无效文件路径")
    p=(root/name).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError("结果文件不存在或越界")
    if sha is not None and sha256_file(p)!=sha:
        raise ValueError("结果文件哈希不一致："+name)
    return p

def verify_outputs(folder,outputs):
    if not isinstance(outputs,dict) or not 1<=len(outputs)<=256:
        raise ValueError("无效输出文件表")
    return {name:checked(folder,name,h) for name,h in outputs.items()}

def scalar_metrics(metrics):
    if not isinstance(metrics,dict):raise ValueError("无效指标")
    return {str(k):v for k,v in metrics.items() if v is None or type(v) in (int,float,str,bool)}

def geometry(roi):
    return tuple(roi[k] for k in ("uid","cx","cy","width","height","angle"))

@dataclass(frozen=True)
class Returned:
    engine:str
    field_id:str
    group:str
    label:str
    run:str
    algorithm:str
    review:str
    metrics:dict
    roi:dict
    masks:dict
    source_signature:dict

def field_hashes(field):
    return {f["sha256"] for f in field["files"]}

def _mask_refs(folder,outputs):
    return {n:(str(checked(folder,n,h)),h) for n,h in outputs.items() if n in MASK_NAMES}

def import_results(handoff,result,source,reader,rois):
    """Require current file signature, stable ROI ID and identical source geometry.
    Result manifests are not digitally signed; hash checks establish file consistency only.
    """
    handoff=Path(handoff).resolve();result=Path(result).resolve()
    m=verify_handoff(handoff)
    sig=source_signature(source,reader)
    if m["source"]!=sig:
        raise ValueError("交接来源与当前切片/场景不一致")
    from dataclasses import asdict
    current={r.uid:r for r in rois}
    fields={}
    for f in m["fields"]:
        uid=f["field_id"]
        if uid in fields or uid not in current or current[uid].legacy_source or geometry(asdict(current[uid]))!=geometry(f["roi"]):
            raise ValueError("ROI身份或坐标已变化；拒绝回传")
        fields[uid]=f
    records=[]
    if m["engine"]=="quant-pro":
        if (result/"preview_log.json").exists():
            raise ValueError("临时预览不是正式结果")
        job=read_json(checked(result,"job.json"));log=read_json(checked(result,"batch_log.json"))
        if job.get("schema")!=1 or log.get("schema")!=1 or log.get("assay")!=job.get("assay"):
            raise ValueError("任务/结果清单不匹配")
        cases=job["cases"]
        if not isinstance(cases,list) or not 1<=len(cases)<=500:raise ValueError("无效任务列表")
        seen=set()
        for i,c in enumerate(cases,1):
            uid=c["field"]
            if uid not in fields or uid in seen:raise ValueError("结果视野ID不属于交接包")
            seen.add(uid)
            f=fields[uid]
            folder=result/f"case_{i:05d}"
            if not (folder/"manifest.json").is_file():continue # unsuccessful fields stay missing
            report=read_json(checked(result,f"case_{i:05d}/manifest.json"))
            if report.get("schema")!=1 or report.get("preview_only") or report.get("field")!=uid or report.get("assay")!=job["assay"] or any(report.get(k)!=c.get(k) for k in ("group","replicate")):
                raise ValueError("结果身份不一致")
            # Conservative first release: all input files must be from handoff.
            # External masks/other inputs require a later explicit provenance adapter.
            inputs=report["sources"]
            if not isinstance(inputs,dict) or "image" not in inputs:
                raise ValueError("缺少原始输入")
            allowed=field_hashes(f)
            for s in inputs.values():
                if s["sha256"] not in allowed:
                    raise ValueError("分析使用了交接包以外的输入；暂不支持回传")
            outputs=report["outputs"]
            verify_outputs(folder,outputs)
            records.append(Returned("quant-pro",uid,str(c["group"]),str(f["label"]),str(result),
                     str(report["algorithm"])+" / "+str(report["software_version"]),
                     "engine_reported_reviewed" if report.get("reviewed") is True else "unreviewed",
                     scalar_metrics(report["metrics"]),f["roi"],_mask_refs(folder,outputs),sig))
    else:
        if m["input_mode"]!="native-yx":
            raise ValueError("Adaptive Lab首版仅支持原始荧光结果回传")
        prov=read_json(checked(result,"provenance.json"))
        if prov.get("schema")!=1 or prov.get("status") not in ("COMPLETE","PARTIAL"):raise ValueError("未完成或未知原始荧光结果")
        checked(result,"algorithm.py",prov["source_sha256"])
        summary=checked(result,"summary.csv",prov["summary_sha256"])
        if summary.stat().st_size>LIMIT:raise ValueError("汇总表过大")
        with summary.open(encoding="utf-8-sig",newline="") as f:rows=list(csv.DictReader(f))
        if len(rows)!=prov["expected_fields"] or not 1<=len(rows)<=500:raise ValueError("结果视野数不一致")
        used=set()
        for i,row in enumerate(rows,1):
            name=f"{i:03d}"
            if row["field"]!=name:raise ValueError("结果行标识不一致")
            if row["status"]!="OK":continue
            info=read_json(checked(result,name+"/field.json",row["field_record_sha256"]))
            hashes=info["source_sha256"]
            if not hashes or any(row.get(k+"_input_sha256")!=h for k,h in hashes.items()):raise ValueError("输入哈希记录不一致")
            matches=[f for f in fields.values() if set(hashes.values())<=field_hashes(f)]
            if len(matches)!=1 or matches[0]["field_id"] in used:
                raise ValueError("不能唯一匹配结果视野；拒绝按行号猜测")
            f=matches[0];uid=f["field_id"];used.add(uid)
            if info["shape"]!=[f["roi"]["height"],f["roi"]["width"]]:raise ValueError("结果尺寸不一致")
            outputs=info["output_sha256"]
            verify_outputs(result/name,outputs)
            metrics={k:v for k,v in row.items() if k not in ("field","status","field_record_sha256","dtype","error") and not k.endswith("_input_sha256")}
            records.append(Returned("adaptive-lab",uid,str(f["group"]),str(f["label"]),str(result),
                      "native-fluorescence / "+str(prov["version"])+" / "+prov["source_sha256"][:12],
                      "unreviewed",metrics,f["roi"],_mask_refs(result/name,outputs),sig))
    if not records:raise ValueError("没有成功且可对应的结果视野")
    return records

def load_mask(record,name,*,alpha=105):
    if type(alpha) is not int or not 0<=alpha<=255:raise ValueError('invalid mask alpha')
    if name not in record.masks:raise ValueError("未知Mask")
    path,sha=record.masks[name];p=Path(path)
    if sha256_file(p)!=sha:raise ValueError("Mask文件已修改")
    h,w=record.roi["height"],record.roi["width"]
    if w*h>16_000_000:raise ValueError("Mask超过显示预算")
    if p.suffix.lower()==".tif":
        with tifffile.TiffFile(p) as f:
            s=f.series[0]
            if len(f.series)!=1 or s.shape!=(h,w) or s.dtype.kind not in "bui":raise ValueError("Mask结构或尺寸不匹配")
            a=s.asarray()
    else:
        with Image.open(p) as im:
            if im.size!=(w,h) or im.mode not in ("1","L"):raise ValueError("Mask结构或尺寸不匹配")
            a=np.asarray(im)
    # Nonzero support only; not instance identity nor cell count.
    rgba=np.zeros((h,w,4),np.uint8);rgba[...,0]=255;rgba[...,1]=80;rgba[...,3]=np.where(a!=0,alpha,0)
    return rgba
