"""Durable references to verified result directories, not copied analysis files."""
from dataclasses import asdict
from pathlib import Path
import hashlib,json
from .analysis_results import import_results
from .analysis_bridge import sha256_file
from .roi_archive import source_signature

MAX_RUNS=100
def fingerprint(rows):
    raw=json.dumps([asdict(r) for r in rows],sort_keys=True,ensure_ascii=False,allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def receipt(handoff,result,rows):
    h=Path(handoff).resolve();r=Path(result).resolve()
    if not rows:raise ValueError("无可归档结果")
    return {"handoff":str(h),"result":str(r),"engine":rows[0].engine,
            "handoff_sha256":sha256_file(h/"handoff.json"),"records_sha256":fingerprint(rows),
            "source":rows[0].source_signature}

def validate_receipts(rows,source=None):
    if not isinstance(rows,list) or len(rows)>MAX_RUNS:raise ValueError("结果归档数量无效")
    keys=set()
    for r in rows:
        if not isinstance(r,dict) or set(r)!={"handoff","result","engine","handoff_sha256","records_sha256","source"}:
            raise ValueError("无效结果归档")
        if r["engine"] not in ("quant-pro","adaptive-lab"):raise ValueError("未知引擎")
        if source is not None and r["source"]!=source:raise ValueError("归档来源不一致")
        for k in ("handoff","result"):
            if not isinstance(r[k],str) or not Path(r[k]).is_absolute() or len(r[k])>8192:raise ValueError("无效归档路径")
        for k in ("handoff_sha256","records_sha256"):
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
            if old!=r:raise ValueError("同一结果目录已发生变化；不覆盖旧记录，请另存新运行目录")
        else:rows.append(r)
    return validate_receipts(rows)

def recheck(rows,source,reader,rois):
    validate_receipts(rows,source_signature(source,reader))
    valid=[];issues=[]
    for r in rows:
        try:
            if sha256_file(Path(r["handoff"])/"handoff.json")!=r["handoff_sha256"]:raise ValueError("交接清单发生变化")
            records=import_results(r["handoff"],r["result"],source,reader,rois)
            if fingerprint(records)!=r["records_sha256"]:raise ValueError("结果记录发生变化")
            valid.extend(records)
        except Exception as exc:
            issues.append(r["engine"]+" | "+r["result"]+" : "+str(exc))
    return valid,issues
