"""Pixel-coordinate annotation exchange, not a vendor file writer."""
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
import math
import re
from .roi import ROI,fits
from .roi_archive import source_signature,encode_archive
from .legacy_annotations import MAX_ROWS

MAX_BYTES=32*1024*1024

def _read(path):
    with Path(path).open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("标注文件超过32 MiB")
    return json.loads(raw)

def _write(path,obj):
    path=Path(path)
    data=json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8")
    if len(data)>MAX_BYTES:
        raise ValueError("标注文件超过32 MiB")
    # Never silently overwrite the slide or any pre-existing file.
    with path.open("xb") as f:
        f.write(data)

def geometry(rois,info):
    if len(rois)>MAX_ROWS or len({r.uid for r in rois})!=len(rois) or not all(fits(r,info) for r in rois):
        raise ValueError("invalid ROI collection")

def export_geojson(path,reader,rois):
    geometry(rois,reader.info)
    features=[]
    for r in rois:
        points=list(r.legacy_points if r.legacy_source and r.legacy_points else r.corners())
        name=r.label or r.legacy_name or ("ROI "+r.uid[:8])
        if r.group:
            name=r.group+" | "+name
        # QuPath-compatible object type and classification, plus optional custom properties.
        properties={"objectType":"annotation","name":name,"bioslide_uid":r.exchange_uid or r.uid,
                    "bioslide_group":r.group,"bioslide_label":r.label,"bioslide_note":r.note,
                    "bioslide_export_count":r.export_count,
                    "bioslide_legacy_name":r.legacy_name,
                    "bioslide_legacy_source":r.legacy_source}
        if r.group:
            properties["classification"]={"name":r.group}
        features.append({"type":"Feature","geometry":{"type":"Polygon","coordinates":[points+[points[0]]]},"properties":properties})
    lv=reader.info.levels[0]
    _write(path,{"type":"FeatureCollection","features":features,
                 "bioslide_coordinate_system":"level0_pixel_edges_top_left_y_down",
                 "bioslide_image":{"width":lv.width,"height":lv.height,
                 "series":getattr(reader,"series",None),"z":getattr(reader,"z",None),"t":getattr(reader,"t",None)}})

def _ring(raw,sx,sy,dx,dy):
    if not isinstance(raw,list) or not 4<=len(raw)<=4097:
        raise ValueError("不支持的多边形顶点数")
    if any(not isinstance(p,list) or len(p)!=2 or any(type(x) not in (int,float) for x in p) for p in raw):
        raise ValueError("不支持的坐标")
    points=[(p[0]*sx+dx,p[1]*sy+dy) for p in raw]
    if not all(math.isfinite(x) and math.isfinite(y) for x,y in points) or points[0]!=points[-1]:
        raise ValueError("非有限坐标或未闭合环")
    points.pop()
    if len(set(points))<3:
        raise ValueError("零面积区域")
    return points

def read_geojson(path,info,*,sx=1.,sy=1.,dx=0.,dy=0.):
    if not all(math.isfinite(x) for x in (sx,sy,dx,dy)) or sx==0 or sy==0:
        raise ValueError("无效坐标转换")
    obj=_read(path)
    return decode_geojson(obj,info,source=Path(path).name,sx=sx,sy=sy,dx=dx,dy=dy)

def decode_geojson(obj,info,*,source="SSI",sx=1.,sy=1.,dx=0.,dy=0.):
    if not all(math.isfinite(x) for x in (sx,sy,dx,dy)) or sx==0 or sy==0:
        raise ValueError("无效坐标转换")
    if isinstance(obj,list):
        rows=obj
    elif isinstance(obj,dict) and obj.get("type")=="FeatureCollection":
        rows=obj.get("features")
    else:
        raise ValueError("未知GeoJSON结构")
    if not isinstance(rows,list) or len(rows)>MAX_ROWS:
        raise ValueError("标注列表无效或超过500项")
    if isinstance(obj,dict) and "bioslide_image" in obj and (sx,sy,dx,dy)==(1.,1.,0.,0.):
        meta=obj["bioslide_image"]
        if not isinstance(meta,dict) or (meta.get("width"),meta.get("height"))!=(info.levels[0].width,info.levels[0].height):
            raise ValueError("GeoJSON原始图像尺寸不匹配")
    accepted,issues=[],[]
    for i,row in enumerate(rows):
        try:
            if row.get("type")!="Feature":
                raise ValueError("不是Feature")
            geom=row["geometry"]
            if geom["type"]!="Polygon" or not isinstance(geom["coordinates"],list) or len(geom["coordinates"])!=1:
                raise ValueError("仅支持无孔单Polygon；其余几何未恢复")
            points=_ring(geom["coordinates"][0],sx,sy,dx,dy)
            xs,ys=zip(*points)
            x0,y0,x1,y1=math.floor(min(xs)),math.floor(min(ys)),math.ceil(max(xs)),math.ceil(max(ys))
            props=row.get("properties") or {}
            if not isinstance(props,dict):
                raise ValueError("无效属性")
            cls=props.get("classification") or {}
            group=props.get("bioslide_group",cls.get("name","") if isinstance(cls,dict) else "")
            name=props.get("name",props.get("Caption",""))
            label=props.get("bioslide_label",name)
            note=props.get("bioslide_note",props.get("Description",""))
            if not all(isinstance(s,str) for s in (group,name,label,note)):
                raise ValueError("无效标注文字")
            exchanged=props.get("bioslide_uid","")
            marker=re.search(r"\n\[BioSlide ROI ([0-9a-f]{32})\]$",note)
            if marker:
                if exchanged and exchanged!=marker.group(1):
                    raise ValueError("标注身份冲突")
                exchanged=marker.group(1)
                note=note[:marker.start()]
                if "bioslide_label" not in props:
                    if " | " in name:
                        group,label=name.split(" | ",1)
                    else:
                        label=name
            if not isinstance(exchanged,str) or (exchanged and not re.fullmatch(r"[0-9a-f]{32}",exchanged)):
                raise ValueError("无效标注交换ID")
            # No claim of preserving third-party IDs or export/use counts.
            # Stable identity from geometry+name, independent of filename and row order.
            canonical=sorted(set(points))
            token=json.dumps([canonical,name,group],ensure_ascii=False,allow_nan=False,separators=(",",":"))
            digest=hashlib.sha256(token.encode()).hexdigest()
            r=ROI((x0+x1)/2,(y0+y1)/2,x1-x0,y1-y0,group=group[:80],label=label[:120],
                  note=note[:500],uid=digest[:32],legacy_source=source[:420]+":"+digest,
                  legacy_name=name[:2048],legacy_kind="GeoJSON Polygon",legacy_points=tuple(points),exchange_uid=exchanged)
            if not fits(r,info):
                raise ValueError("坐标超出原图边界")
            accepted.append(r)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
            issues.append(f"第{i+1}项：{exc}")
    return accepted,issues

def export_portable(path,source,reader,rois):
    _write(path,{"format":"bioslide-rois","archive":encode_archive(source,reader,rois)})

def read_portable(path,source,reader):
    obj=_read(path)
    if not isinstance(obj,dict) or obj.get("format")!="bioslide-rois":
        raise ValueError("不是BioSlide标注备份")
    record=obj["archive"]
    if record.get("version")!=1:
        raise ValueError("不支持的备份版本")
    original=record["source"]
    current=source_signature(source,reader)
    # Allow path and timestamp to change on copy; require all other fields.
    # This is not a content hash, caller must confirm same specimen.
    if {k:v for k,v in original.items() if k not in ("path","mtime_ns")}!={k:v for k,v in current.items() if k not in ("path","mtime_ns")}:
        raise ValueError("备份与当前切片尺寸、位深、校准或场景不匹配")
    rows=record["rois"]
    if not isinstance(rows,list) or len(rows)>MAX_ROWS:
        raise ValueError("无效标注列表")
    result=[ROI(**r) for r in rows]
    geometry(result,reader.info)
    return result,Path(original["path"]).name

def merge_portable(existing,incoming,info):
    result=list(existing)
    ids={r.uid:r for r in result}
    for r in incoming:
        if r.uid in ids:
            if ids[r.uid]!=r:
                raise ValueError("同一ROI已有不同编辑；未覆盖，请先处理冲突")
            continue
        result.append(r)
        ids[r.uid]=r
    geometry(result,info)
    return result
