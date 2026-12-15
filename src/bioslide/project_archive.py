"""Versioned multi-slide metadata archive. No pixel embedding or source writes."""
from pathlib import Path
import json
import math
import hashlib
import numpy as np
from .roi_archive import encode_archive,source_signature
from .roi import ROI
from .annotation_exchange import geometry,merge_portable
from .reader import Level,SlideInfo
from .preferences import encode_view,decode_view,signature
from .display_recipe import parse_recipe
from .open_slide import select_backend
from .result_registry import validate_receipts
from . import measurements as measure

MAX_SLIDES=500
MAX_BYTES=64*1024*1024

def capture(path,reader,rois,state,dpr,recipe):
    return {"path":str(Path(path).resolve()),"archive":encode_archive(path,reader,rois),
            "view":encode_view(path,reader,state,dpr),"recipe":recipe}

def placeholder(path):
    return {"path":str(Path(path).resolve()),"archive":None,"view":None,"recipe":None}

def _info(sig):
    if not isinstance(sig,dict):
        raise ValueError("invalid source signature")
    for k in ("width","height","size","mtime_ns"):
        if type(sig.get(k)) is not int or sig[k]<0:
            raise ValueError("invalid source metadata")
    if not isinstance(sig["channels"],list) or not all(isinstance(x,str) for x in sig["channels"]):
        raise ValueError("invalid channel metadata")
    for k in ("series","z","t"):
        if sig.get(k) is not None and (type(sig[k]) is not int or sig[k]<0):
            raise ValueError("invalid scene index")
    return SlideInfo((Level(sig["width"],sig["height"]),),tuple(sig["channels"]),sig["dtype"],
                     sig["pixel_size_x_um"],sig["pixel_size_y_um"])

def validate_entry(entry):
    if not isinstance(entry,dict) or not {"path","archive","view","recipe"}<=set(entry) or set(entry)-{"path","archive","view","recipe","result_receipts","measurements"}:
        raise ValueError("invalid project slide")
    path=entry["path"]
    if not isinstance(path,str) or not path or len(path)>8192:
        raise ValueError("invalid project source path")
    select_backend(path)
    arc=entry["archive"]
    if arc is None:
        if entry["view"] is not None or entry["recipe"] is not None or entry.get("result_receipts",[]) or entry.get("measurements",[]):
            raise ValueError("unverified project entry has view or recipe")
        return
    if not isinstance(arc,dict) or arc.get("version")!=1 or arc["source"].get("path")!=path:
        raise ValueError("invalid project archive")
    info=_info(arc["source"])
    validate_receipts(entry.get("result_receipts",[]),arc["source"],allow_detached=True)
    measure.decode(entry.get("measurements",[]),info)
    if not isinstance(arc["rois"],list) or len(arc["rois"])>500:
        raise ValueError("invalid project ROI list")
    geometry([ROI(**r) for r in arc["rois"]],info)
    view=entry["view"]
    if view is not None:
        if not isinstance(view,dict) or view.get("version")!=1 or view.get("source",{}).get("path")!=path:
            raise ValueError("invalid project view")
        if view["source"]!={k:v for k,v in arc["source"].items() if k not in ("dtype","pixel_size_x_um","pixel_size_y_um")}:
            raise ValueError("project view source mismatch")
    if entry["recipe"] is not None:
        parse_recipe(entry["recipe"],info)

def validate_project(obj):
    if not isinstance(obj,dict) or obj.get("format")!="bioslide-project" or obj.get("version")!=1:
        raise ValueError("unsupported project format")
    entries=obj.get("slides")
    if not isinstance(entries,list) or not 1<=len(entries)<=MAX_SLIDES:
        raise ValueError("项目需含1–500张切片")
    for entry in entries:
        validate_entry(entry)
    if len({e["path"] for e in entries})!=len(entries):
        raise ValueError("项目内存在重复切片路径")
    return entries

def project_bytes(entries):
    obj={"format":"bioslide-project","version":1,"slides":list(entries)}
    validate_project(obj)
    raw=json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8")
    if len(raw)>MAX_BYTES:
        raise ValueError("项目超过64 MiB")
    return raw

def save_project(path,entries):
    raw=project_bytes(entries)
    with Path(path).open("xb") as f:
        f.write(raw)

def load_project(path):
    with Path(path).open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("项目超过64 MiB")
    return validate_project(json.loads(raw))

def local_entry(path,records):
    """Recover one unambiguous previous local archive, or report missing/ambiguous.
    Never interpret missing records as verified empty history.
    """
    p=Path(path)
    matches=[a for a in records if isinstance(a,dict) and a.get("source",{}).get("path")==str(p.resolve())]
    if not matches:
        return placeholder(path)
    stat=p.stat()
    current=[a for a in matches if a["source"].get("size")==stat.st_size and a["source"].get("mtime_ns")==stat.st_mtime_ns]
    # Prefer a current single-series TIFF archive over its identical old schema.
    if len(current)==2 and {a["source"].get("series") for a in current}=={None,0}:
        old=next(a for a in current if a["source"]["series"] is None)
        new=next(a for a in current if a["source"]["series"]==0)
        if old["rois"]==new["rois"]:
            current=[new]
    if len(current)!=1:
        raise ValueError(f"{p.name} 存在多个场景或旧版本标注；请先打开并核对对应切片")
    arc=current[0]
    entry={"path":arc["source"]["path"],"archive":arc,"view":None,"recipe":None}
    validate_entry(entry)
    return entry

def check_target(entry,path,reader,*,relinked=False):
    """Metadata match, not a content hash. Relink must be explicitly confirmed."""
    validate_entry(entry)
    arc=entry["archive"]
    if arc is None:
        return [],None,None
    old=dict(arc["source"])
    now=source_signature(path,reader)
    legacy_single=(old.get("series") is None and getattr(reader,"_series_count",0)==1 and getattr(reader,"series",None)==0)
    if legacy_single:
        old["series"]=0
    ignored={"path","mtime_ns"} if relinked else set()
    if {k:v for k,v in old.items() if k not in ignored}!={k:v for k,v in now.items() if k not in ignored}:
        raise ValueError("项目标注与当前原图/场景/位深/校准不匹配")
    rows=[ROI(**r) for r in arc["rois"]]
    geometry(rows,reader.info)
    view=entry["view"]
    if view is not None:
        view={"version":1,"source":signature(path,reader),"view":view["view"]}
        if decode_view(path,reader,view,1.) is None:
            raise ValueError("项目视野无效")
    recipe=entry["recipe"]
    if recipe is not None:
        parse_recipe(recipe,reader.info)
    return rows,view,recipe

def restore_entry(entry,path,reader,existing,*,relinked=False):
    rows,view,recipe=check_target(entry,path,reader,relinked=relinked)
    return merge_portable(existing,rows,reader.info),view,recipe

def legacy_tiff_archive(path,reader,settings):
    """Read old TIFF archive only when scene zero is the sole possible scene."""
    if not hasattr(reader,"_series_count"):
        return None
    old=source_signature(path,reader)
    old["series"]=None
    key="roi_annotations/"+hashlib.sha256(json.dumps(old,sort_keys=True,ensure_ascii=False,allow_nan=False).encode("utf-8")).hexdigest()
    raw=settings.value(key)
    if raw is None:
        return None
    if reader._series_count!=1 or reader.series!=0:
        raise ValueError("发现旧版未记录Series的TIFF标注；多场景不能自动关联")
    arc=json.loads(raw)
    if arc.get("version")!=1 or arc.get("source")!=old:
        raise ValueError("旧TIFF归档来源不一致")
    rows=[ROI(**r) for r in arc["rois"]]
    geometry(rows,reader.info)
    return rows
