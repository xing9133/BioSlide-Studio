"""Local per-slide annotation archive; no image changes or network access."""
from dataclasses import asdict
import hashlib
import json
from .preferences import signature
from .roi import ROI,fits

def source_signature(path,reader):
    record=signature(path,reader)
    record.update(dtype=reader.info.dtype,pixel_size_x_um=reader.info.pixel_size_x_um,
                  pixel_size_y_um=reader.info.pixel_size_y_um)
    return record

def archive_key(path,reader):
    record=source_signature(path,reader)
    raw=json.dumps(record,sort_keys=True,ensure_ascii=False,allow_nan=False)
    return "roi_annotations/"+hashlib.sha256(raw.encode("utf-8")).hexdigest()

def encode_archive(path,reader,rois):
    if len(rois)>500 or len({r.uid for r in rois})!=len(rois) or not all(fits(r,reader.info) for r in rois):
        raise ValueError("invalid ROI archive")
    return {"version":1,"source":source_signature(path,reader),"rois":[asdict(r) for r in rois]}

def decode_archive(path,reader,record):
    if not isinstance(record,dict) or record.get("version")!=1 or record.get("source")!=source_signature(path,reader):
        raise ValueError("ROI archive source mismatch")
    rows=record.get("rois")
    if not isinstance(rows,list) or len(rows)>500:
        raise ValueError("invalid ROI archive")
    result=[ROI(**r) for r in rows]
    if len({r.uid for r in result})!=len(result) or not all(fits(r,reader.info) for r in result):
        raise ValueError("invalid ROI archive geometry")
    return result

def group_color(group):
    if not group:
        return "#57d4ee"
    palette=("#57d4ee","#86e0a2","#ff9b72","#dca5ff","#f6d46d","#ff87b7","#8bb9ff","#b8e479")
    return palette[int(hashlib.sha256(group.encode("utf-8")).hexdigest()[:8],16)%len(palette)]
