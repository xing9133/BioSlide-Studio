"""Durable references to verified result directories, not copied analysis files."""
from dataclasses import asdict
from pathlib import Path,PureWindowsPath,PurePosixPath
import hashlib,json
from .analysis_results import import_results,checked,read_json
from .analysis_bridge import sha256_file
from .roi_archive import source_signature

MAX_RUNS=100
def fingerprint(rows):
    raw=json.dumps([asdict(r) for r in rows],sort_keys=True,ensure_ascii=False,allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def manifest_fingerprint(result,engine):
    """Pin the small engine manifests that declare output file hashes."""
    root=Path(result).resolve()
    if engine=="quant-pro":
        names=["job.json","batch_log.json"]
        job=read_json(checked(root,"job.json"))
        cases=job["cases"]
        if not isinstance(cases,list) or not 1<=len(cases)<=500:raise ValueError("无效任务列表")
        names.extend(f"case_{i:05d}/manifest.json" for i in range(1,len(cases)+1)
                     if (root/f"case_{i:05d}"/"manifest.json").is_file())
    elif engine=="adaptive-lab":
        names=["provenance.json","summary.csv"]
        prov=read_json(checked(root,"provenance.json"))
        count=prov["expected_fields"]
        if type(count) is not int or not 1<=count<=500:raise ValueError("无效结果数量")
        names.extend(f"{i:03d}/field.json" for i in range(1,count+1)
                     if (root/f"{i:03d}"/"field.json").is_file())
    else:raise ValueError("未知引擎")
    hashes={}
    for name in names:
        p=checked(root,name)
        if p.stat().st_size>32*1024*1024:raise ValueError("结果清单过大")
        hashes[name]=sha256_file(p)
    return hashlib.sha256(json.dumps(hashes,sort_keys=True).encode("utf-8")).hexdigest()

def receipt(handoff,result,rows):
    h=Path(handoff).resolve();r=Path(result).resolve()
    if not rows:raise ValueError("无可归档结果")
    return {"handoff":str(h),"result":str(r),"engine":rows[0].engine,
            "handoff_sha256":sha256_file(h/"handoff.json"),"records_sha256":fingerprint(rows),
            "source":rows[0].source_signature,
            "manifest_sha256":manifest_fingerprint(r,rows[0].engine)}

def source_compatible(old,new):
    # Relinked references are retained, never treated as verified against new pixels.
    return isinstance(old,dict) and isinstance(new,dict) and (
        {k:v for k,v in old.items() if k not in ("path","mtime_ns")}==
        {k:v for k,v in new.items() if k not in ("path","mtime_ns")})

def index_key(source):
    raw=json.dumps(source,sort_keys=True,ensure_ascii=False,allow_nan=False)
    return "analysis_receipts/"+hashlib.sha256(raw.encode("utf-8")).hexdigest()

def validate_receipts(rows,source=None,*,allow_detached=False):
    if not isinstance(rows,list) or len(rows)>MAX_RUNS:raise ValueError("结果归档数量无效")
    keys=set()
    for r in rows:
        required={"handoff","result","engine","handoff_sha256","records_sha256","source"}
        if not isinstance(r,dict) or not required<=set(r) or set(r)-required-{"manifest_sha256"}:
            raise ValueError("无效结果归档")
        if r["engine"] not in ("quant-pro","adaptive-lab"):raise ValueError("未知引擎")
        if not isinstance(r["source"],dict):raise ValueError("无效归档来源")
        if source is not None and r["source"]!=source and not (allow_detached and source_compatible(r["source"],source)):
            raise ValueError("归档来源不一致")
        for k in ("handoff","result"):
            if not isinstance(r[k],str) or not (PureWindowsPath(r[k]).is_absolute() or PurePosixPath(r[k]).is_absolute()) or len(r[k])>8192:raise ValueError("无效归档路径")
        for k in ("handoff_sha256","records_sha256")+(("manifest_sha256",) if "manifest_sha256" in r else ()):
            if not isinstance(r[k],str) or len(r[k])!=64 or any(c not in "0123456789abcdef" for c in r[k]):raise ValueError("无效校验值")
        key=(r["handoff"],r["result"])
        if key in keys:raise ValueError("重复归档")
        keys.add(key)
    return rows

def merge_receipts(existing,new):
    rows=list(existing)
    for r in new:
        old=next((x for x in rows if (x["handoff"],x["result"])==(r["handoff"],r["result"])),None)
        if old is not None:
            # Upgrade legacy receipts only after the imported record identity matches.
            if old!=r:
                if "manifest_sha256" not in old and {k:v for k,v in r.items() if k!="manifest_sha256"}==old:
                    rows[rows.index(old)]=r
                else:raise ValueError("同一结果目录已发生变化；不覆盖旧记录，请另存新运行目录")
        else:rows.append(r)
    return validate_receipts(rows)

def recheck(rows,source,reader,rois):
    sig=source_signature(source,reader)
    validate_receipts(rows,sig,allow_detached=True)
    valid=[];issues=[]
    for r in rows:
        try:
            if r["source"]!=sig:
                raise ValueError("原始切片身份已变更；保留历史引用但不自动显示")
            if sha256_file(Path(r["handoff"])/"handoff.json")!=r["handoff_sha256"]:raise ValueError("交接清单发生变化")
            if "manifest_sha256" in r and manifest_fingerprint(r["result"],r["engine"])!=r["manifest_sha256"]:
                raise ValueError("分析清单发生变化")
            records=import_results(r["handoff"],r["result"],source,reader,rois)
            if fingerprint(records)!=r["records_sha256"]:raise ValueError("结果记录发生变化")
            valid.extend(records)
        except Exception as exc:
            issues.append(r["engine"]+" | "+r["result"]+" : "+str(exc))
    return valid,issues
