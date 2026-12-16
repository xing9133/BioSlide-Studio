"""Conservative exchange with SaiViewer's JSON tracePoints sidecar."""
from pathlib import Path
from dataclasses import replace
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import csv
import io

from .roi import ROI, fits
from .legacy_annotations import MAX_ROWS,same_vertices

MAX_BYTES=32*1024*1024
HASH_CHUNK_SIZE=32768

def ensure_closed():
    """Refuse a sidecar write while SaiViewer may later overwrite it from memory."""
    if os.name!="nt":return
    result=subprocess.run(["tasklist","/FI","IMAGENAME eq Saiviewer.exe","/FO","CSV","/NH"],
                          capture_output=True,text=True,encoding="mbcs",errors="replace",check=True)
    for row in csv.reader(io.StringIO(result.stdout)):
        if row and row[0].casefold()=="saiviewer.exe":
            raise RuntimeError("Close SaiViewer before syncing; its in-memory annotations could overwrite the sidecar")

def _image_id(slide):
    """Mirror SaiViewer's sampled-content MD5 used in its sidecar filenames."""
    slide=Path(slide)
    source=slide
    if slide.suffix.casefold()==".mrxs":
        companion=slide.with_suffix("")/"Data0004.dat"
        if companion.is_file():source=companion
    size=source.stat().st_size
    digest=hashlib.md5()
    with source.open("rb") as stream:
        digest.update(stream.read(min(HASH_CHUNK_SIZE,size)))
        if size>HASH_CHUNK_SIZE:
            stream.seek(max(0,size-HASH_CHUNK_SIZE))
            digest.update(stream.read(HASH_CHUNK_SIZE))
    value=digest.hexdigest()
    if slide.suffix.casefold()==".tiff":value+="TIFF"
    return value

def locate_sidecar(slide):
    """Find the unique SaiViewer setting for this slide by its recorded filename."""
    slide=Path(slide).resolve()
    folder=slide.parent/"SaiviewerSetting"
    if not folder.is_dir():
        raise FileNotFoundError(f"SaiViewer sidecar folder not found: {folder}")
    matches=[]
    for setting_path in folder.glob("*-setting.json"):
        try:
            raw=setting_path.read_bytes()
            if len(raw)>4*1024*1024:continue
            setting=json.loads(raw.decode("utf-8-sig"))
        except (OSError,ValueError,UnicodeError):
            continue
        if isinstance(setting,dict) and str(setting.get("filename","" )).casefold()==slide.stem.casefold():
            matches.append((setting_path,setting))
    if len(matches)!=1:
        raise ValueError(f"Expected one SaiViewer setting for {slide.name}; found {len(matches)}")
    setting_path,setting=matches[0]
    image_id=setting.get("md5")
    if not isinstance(image_id,str) or not image_id or Path(image_id).name!=image_id:
        raise ValueError("SaiViewer setting has no safe image identifier")
    actual_id=_image_id(slide)
    if actual_id!=image_id:
        raise ValueError("SaiViewer image fingerprint does not match this slide; refusing to read or write its ROI sidecar")
    points=folder/f"{image_id}-tracePoints.json"
    mapping=folder/f"{image_id}-bioslide-sync.json"
    return {"setting":setting_path,"tracepoints":points,"mapping":mapping,
            "image_id":image_id,"setting_data":setting}

def _read_json(path,*,limit=MAX_BYTES,missing=None):
    path=Path(path)
    try:raw=path.read_bytes()
    except FileNotFoundError:
        if missing is not None:return missing
        raise
    if len(raw)>limit:raise ValueError(f"SaiViewer JSON exceeds {limit} bytes")
    return json.loads(raw.decode("utf-8-sig")),hashlib.sha256(raw).hexdigest()

def _mapping(sidecar,info):
    obj,_=_read_json(sidecar["mapping"],limit=4*1024*1024,missing=({"version":1,"annotations":[]},""))
    if not isinstance(obj,dict) or obj.get("version")!=1 or obj.get("image_id") not in (None,sidecar["image_id"]):
        raise ValueError("SaiViewer sync mapping does not match this image")
    rows=obj.get("annotations",[])
    if not isinstance(rows,list) or len(rows)>MAX_ROWS:raise ValueError("Invalid SaiViewer sync mapping")
    ids=set();uids=set()
    for row in rows:
        if not isinstance(row,dict) or type(row.get("saiviewer_id")) is not int or not isinstance(row.get("bioslide_uid"),str):
            raise ValueError("Invalid SaiViewer sync identity")
        if not isinstance(row.get("group",""),str) or not isinstance(row.get("note",""),str):
            raise ValueError("Invalid SaiViewer sync metadata")
        if row["saiviewer_id"] in ids or row["bioslide_uid"] in uids:
            raise ValueError("Duplicate SaiViewer sync identity")
        ids.add(row["saiviewer_id"]);uids.add(row["bioslide_uid"])
    return rows

def _points(shape):
    raw=shape.get("points",shape.get("oldpoints"))
    if not isinstance(raw,list) or not 3<=len(raw)<=4096:return None
    result=[]
    for p in raw:
        if isinstance(p,dict):x,y=p.get("x"),p.get("y")
        elif isinstance(p,(list,tuple)) and len(p)==2:x,y=p
        else:return None
        if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not math.isfinite(y):return None
        result.append((float(x),float(y)))
    if len(set(result))<3:return None
    return tuple(result)

def _bounds(points):
    xs=[p[0] for p in points];ys=[p[1] for p in points]
    x0,y0,x1,y1=min(xs),min(ys),max(xs),max(ys)
    return x0,y0,x1,y1

def read_tracepoints(slide,info):
    """Read SaiViewer polygons as reviewed, protected history ROIs."""
    sidecar=locate_sidecar(slide)
    setting=sidecar["setting_data"]
    size=setting.get("imageSize") or {}
    level=info.levels[0]
    if (size.get("x"),size.get("y"))!=(level.width,level.height):
        raise ValueError("SaiViewer setting dimensions do not match the open slide")
    raw,digest=_read_json(sidecar["tracepoints"],missing=([],hashlib.sha256(b"[]").hexdigest()))
    if not isinstance(raw,list) or len(raw)>MAX_ROWS:raise ValueError("Invalid SaiViewer ROI list")
    mapping=_mapping(sidecar,info)
    by_id={row["saiviewer_id"]:row for row in mapping}
    accepted=[];issues=[]
    for index,shape in enumerate(raw):
        if not isinstance(shape,dict):
            issues.append(f"row {index+1}: not an object");continue
        kind=shape.get("type")
        if kind not in ("polygon","rect","path"):
            # Text measurement labels are paired display objects, not separate ROIs.
            if kind not in ("number_n","number_area","number_length"):
                issues.append(f"row {index+1}: unsupported type {kind!r}")
            continue
        points=_points(shape)
        if points is None:
            issues.append(f"row {index+1}: invalid polygon vertices");continue
        x0,y0,x1,y1=_bounds(points)
        if x1<=x0 or y1<=y0:
            issues.append(f"row {index+1}: zero-area polygon");continue
        name=shape.get("Cname") or str(shape.get("name","")).splitlines()[0] or f"SaiViewer ROI {shape.get('id',index+1)}"
        if not isinstance(name,str):name=f"SaiViewer ROI {shape.get('id',index+1)}"
        identity=shape.get("id")
        token=f"{sidecar['image_id']}:{identity if identity is not None else index}"
        uid=hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
        link=by_id.get(identity) if type(identity) is int else None
        roi=ROI((x0+x1)/2,(y0+y1)/2,max(1,math.ceil(x1)-math.floor(x0)),max(1,math.ceil(y1)-math.floor(y0)),
                group=(link or {}).get("group",""),label=name[:120],note=(link or {}).get("note",""),uid=uid,
                legacy_source=f"SaiViewer:{sidecar['image_id']}:{identity}",
                legacy_name=str(shape.get("name",name))[:2048],legacy_kind="SaiViewer polygon",
                legacy_points=points,exchange_uid=(link or {}).get("bioslide_uid",""))
        if not fits(roi,info):
            issues.append(f"row {index+1}: polygon outside slide bounds");continue
        accepted.append(roi)
    return accepted,issues,sidecar,digest

def _same_points(a,b,tol=1e-6):
    if len(a)!=len(b):return False
    for seq in (b,b[::-1]):
        for j,q in enumerate(seq):
            if math.dist(a[0],q)<=tol and all(math.dist(p,seq[(i+j)%len(seq)])<=tol for i,p in enumerate(a)):
                return True
    return False

def merge_reviewed(existing,incoming,info):
    """Merge SaiViewer snapshots by stable vendor ID, updating moved/renamed ROIs."""
    result=list(existing);by_uid={r.uid:r for r in result}
    for row in incoming:
        if not row.legacy_source or not fits(row,info):raise ValueError("invalid SaiViewer history ROI")
        matches=[old for old in result if old.legacy_source==row.legacy_source]
        if row.exchange_uid:
            linked=[old for old in result if row.exchange_uid in (old.uid,old.exchange_uid)]
            matches=list({old.uid:old for old in matches+linked}.values())
        if len(matches)>1:raise ValueError("SaiViewer ROI identity matches multiple BioSlide records")
        if matches:
            old=matches[0]
            if old.uid!=row.uid or old!=row:
                updated=replace(row,uid=old.uid,export_count=old.export_count,
                                exchange_uid=row.exchange_uid or old.exchange_uid)
                result[result.index(old)]=updated
                by_uid.pop(old.uid,None);by_uid[updated.uid]=updated
            continue
        old=by_uid.get(row.uid)
        if old is not None:
            updated=replace(row,uid=old.uid,export_count=old.export_count,
                            exchange_uid=row.exchange_uid or old.exchange_uid)
            result[result.index(old)]=updated;by_uid[updated.uid]=updated
            continue
        same=[old for old in result if same_vertices(old,row,tol=1e-6)]
        if same:
            if any((old.group,old.label,old.note)==(row.group,row.label,row.note) for old in same):continue
            raise ValueError("Same geometry has different SaiViewer identities; review the possible duplicate")
        result.append(row);by_uid[row.uid]=row
        if len(result)>MAX_ROWS:raise ValueError("SaiViewer merge exceeds ROI limit")
    return result

def _shape_for(roi,ident):
    points=[{"x":float(x),"y":float(y)} for x,y in roi.corners()]
    return {"type":"polygon","version":"4.0.0-rc.1","originX":"center","originY":"center",
            "left":roi.cx,"top":roi.cy,"width":roi.width,"height":roi.height,
            "fill":"transparent","stroke":"#0000FF","strokeWidth":0.12,"strokeDashArray":None,
            "strokeLineCap":"round","strokeDashOffset":0,"strokeLineJoin":"round","strokeMiterLimit":4,
            "scaleX":1,"scaleY":1,"angle":0,"flipX":False,"flipY":False,"opacity":1,
            "shadow":None,"visible":True,"backgroundColor":"","fillRule":"nonzero","paintFirst":"fill",
            "globalCompositeOperation":"source-over","skewX":0,"skewY":0,"points":points,"oldpoints":points,
            "id":ident,"viewportTransform":[],"filtertype":"rect","truetype":"polygon",
            "Cname":roi.label or f"ROI {roi.uid[:8]}","initialAngle":0,"name":roi.label or f"ROI {roi.uid[:8]}",
            "parentsId":None}

def _atomic_json(path,obj,*,backup=True):
    path=Path(path)
    data=(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")
    if len(data)>MAX_BYTES:raise ValueError("SaiViewer sidecar exceeds size limit")
    backup_path=None
    if backup and path.exists():
        stamp=time.strftime("%Y%m%d-%H%M%S")+f"-{time.time_ns()%1_000_000_000:09d}"
        backup_path=path.with_name(path.name+f".bioslide-backup-{stamp}")
        if backup_path.exists():raise FileExistsError(backup_path)
        shutil.copy2(path,backup_path)
    fd,temp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        try:os.unlink(temp)
        except FileNotFoundError:pass
    return str(backup_path) if backup_path else None

def write_new_rois(slide,info,rois,*,confirmed=False):
    """Append only new BioSlide rectangles; preserve every existing SaiViewer record."""
    if not confirmed:raise ValueError("Confirm that SaiViewer is closed and sidecar backups are acceptable")
    ensure_closed()
    sidecar=locate_sidecar(slide)
    size=sidecar["setting_data"].get("imageSize") or {};level=info.levels[0]
    if (size.get("x"),size.get("y"))!=(level.width,level.height):raise ValueError("SaiViewer setting dimensions do not match the open slide")
    raw,before_hash=_read_json(sidecar["tracepoints"],missing=([],hashlib.sha256(b"[]").hexdigest()))
    if not isinstance(raw,list) or len(raw)>MAX_ROWS:raise ValueError("Invalid SaiViewer ROI list")
    mapping=_mapping(sidecar,info)
    by_uid={row["bioslide_uid"]:row for row in mapping}
    by_id={row["saiviewer_id"]:row for row in mapping}
    candidates=[r for r in rois if not r.legacy_source and not r.export_count]
    if len(candidates)>MAX_ROWS:raise ValueError("Too many new ROIs for SaiViewer")
    next_id=max([shape.get("id",0) for shape in raw if isinstance(shape,dict) and type(shape.get("id")) is int]+[0])+1
    added=[];adopted=[];synced_uids=[]
    for roi in candidates:
        if not fits(roi,info):raise ValueError("BioSlide ROI lies outside slide bounds")
        expected=tuple(roi.corners())
        link=by_uid.get(roi.uid)
        if link:
            existing=next((shape for shape in raw if isinstance(shape,dict) and shape.get("id")==link["saiviewer_id"]),None)
            if existing is None:raise ValueError(f"SaiViewer ROI id {link['saiviewer_id']} disappeared; refusing to recreate it silently")
            actual=_points(existing)
            if actual is None or not _same_points(expected,actual):
                raise ValueError(f"SaiViewer ROI id {link['saiviewer_id']} changed; import and review the external edit first")
            synced_uids.append(roi.uid)
            continue
        exact=[];same_geometry=[]
        for shape in raw:
            if not isinstance(shape,dict) or shape.get("type") not in ("polygon","rect","path"):continue
            points=_points(shape)
            if points is None or not _same_points(expected,points):continue
            same_geometry.append(shape)
            if (shape.get("Cname") or str(shape.get("name","")).splitlines()[0])==(roi.label or f"ROI {roi.uid[:8]}"):
                exact.append(shape)
        if len(exact)==1:
            ident=exact[0].get("id")
            if type(ident) is not int:raise ValueError("Matching SaiViewer ROI has no numeric id")
            mapping.append({"bioslide_uid":roi.uid,"saiviewer_id":ident,"group":roi.group,"note":roi.note})
            by_uid[roi.uid]=mapping[-1];by_id[ident]=mapping[-1]
            adopted.append(ident);synced_uids.append(roi.uid);continue
        if same_geometry:raise ValueError("An overlapping or duplicate SaiViewer polygon exists; refusing an ambiguous sync")
        ident=next_id;next_id+=1
        raw.append(_shape_for(roi,ident));mapping.append({"bioslide_uid":roi.uid,"saiviewer_id":ident,
                                                          "group":roi.group,"note":roi.note})
        by_uid[roi.uid]=mapping[-1];by_id[ident]=mapping[-1];added.append(ident);synced_uids.append(roi.uid)
    backups=[]
    if added:
        # Detect concurrent SaiViewer changes after our read and before replacement.
        current=sidecar["tracepoints"].read_bytes() if sidecar["tracepoints"].exists() else b"[]"
        if hashlib.sha256(current).hexdigest()!=before_hash:raise RuntimeError("SaiViewer sidecar changed during sync; reopen and retry")
        backup=_atomic_json(sidecar["tracepoints"],raw)
        if backup:backups.append(backup)
    if added or adopted:
        backup=_atomic_json(sidecar["mapping"],{"version":1,"image_id":sidecar["image_id"],"annotations":mapping},backup=True)
        if backup:backups.append(backup)
    return {"added_ids":added,"adopted_ids":adopted,"bioslide_uids":synced_uids,"tracepoints":str(sidecar["tracepoints"]),
            "mapping":str(sidecar["mapping"]),"backup_paths":backups,"backup_created":bool(backups)}
