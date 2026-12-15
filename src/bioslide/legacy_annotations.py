"""Read-only legacy annotation candidate discovery and reviewed import.
No proprietary binary decoding or implicit coordinate alignment.
"""
from pathlib import Path
import hashlib
import math
import re
import xml.etree.ElementTree as ET
from .roi import ROI, fits

MAX_BYTES=4*1024*1024
MAX_ROWS=500

def candidates(path):
    p=Path(path)
    # Search exact related filenames only; no recursive crawl or metadata write.
    names={p.stem.casefold()+s for s in (".xml","_annotations.xml",".annotations.xml","_annotation.xml",".annotation.xml",".json",".geojson",".dat",".csv",".ini",".bioslide-rois.json")}
    names.update(p.name.casefold()+s for s in (".xml",".json",".geojson",".dat",".csv"))
    result=[]
    for folder in (p.parent,p.parent/p.stem):
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            n=item.name.casefold()
            if item.is_file() and (n in names or (folder!=p.parent and ("annotat" in n or "roi" in n or "标注" in n) and item.suffix.lower() in (".xml",".json",".geojson",".dat",".csv",".ini"))):
                result.append(item)
            if len(result)>=100:
                return tuple(sorted(set(result),key=str))
    return tuple(sorted(set(result),key=str))

def _tag(node):
    return node.tag.rsplit("}",1)[-1].lower()

def read_caseviewer(path,info,*,sx=1.,sy=1.,dx=0.,dy=0.):
    """Documented destination/annotations/*/p x,y XML subset.
    Input scale/offset is explicit. All accepted annotations are conservative
    exclusion rectangles, not exact exportable ROIs.
    """
    if not all(math.isfinite(x) for x in (sx,sy,dx,dy)) or sx==0 or sy==0:
        raise ValueError("无效坐标变换")
    path=Path(path)
    with path.open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("标注XML超过4 MiB上限")
    # Reject DTD/entities, including UTF-16/32 encoded declarations.
    if re.search(br"<!\s*(DOCTYPE|ENTITY)",raw.replace(b"\x00",b""),re.I):
        raise ValueError("不支持含DTD或实体声明的XML")
    root=ET.fromstring(raw)
    dest=root if _tag(root)=="destination" else next((n for n in root if _tag(n)=="destination"),None)
    ann=next((n for n in dest if _tag(n)=="annotations"),None) if dest is not None else None
    if ann is None:
        raise ValueError("不是已识别的3DHISTECH destination/annotations XML；未导入")
    rows=list(ann)
    if len(rows)>MAX_ROWS:
        raise ValueError("单文件标注超过500项，未导入")
    digest=hashlib.sha256(raw).hexdigest()
    accepted,issues=[],[]
    for i,row in enumerate(rows):
        name=row.get("name","")
        kind=row.get("type","")
        try:
            if len(name)>2048 or len(kind)>100:
                raise ValueError("原标注文字过长")
            points=[(float(p.attrib["x"])*sx+dx,float(p.attrib["y"])*sy+dy) for p in row if _tag(p)=="p"]
            if not 3<=len(points)<=4096 or any(not math.isfinite(x) or not math.isfinite(y) for x,y in points):
                raise ValueError("不是受支持的区域点集")
            if points[0]==points[-1]:
                points.pop()
            if len(points)<3:
                raise ValueError("区域点数不足")
            xs,ys=zip(*points)
            x0,y0,x1,y1=math.floor(min(xs)),math.floor(min(ys)),math.ceil(max(xs)),math.ceil(max(ys))
            if x1<=x0 or y1<=y0:
                raise ValueError("零面积区域")
            corners={(min(xs),min(ys)),(max(xs),min(ys)),(max(xs),max(ys)),(min(xs),max(ys))}
            rectangle=len(points)==4 and set(points)==corners
            # Unknown type can be accepted only if explicit four rectangle corners.
            # Other recognized polygon types are protected by their bounding box.
            if not rectangle and kind.casefold() not in ("polygon","freehand","free hand","rectangle","rect"):
                raise ValueError("未知几何类型；无法保证覆盖完整历史区域")
            uid=hashlib.sha256(f"{digest}:{i}".encode()).hexdigest()[:32]
            roi=ROI((x0+x1)/2,(y0+y1)/2,x1-x0,y1-y0,0.,
                    label=name[:120],uid=uid,legacy_source=f"{path.name[:420]}:{digest}",
                    legacy_name=name,legacy_kind=kind,legacy_points=tuple(points))
            if not fits(roi,info):
                raise ValueError("坐标超出原图边界；请检查来源/比例/偏移")
            accepted.append(roi)
        except (ValueError,KeyError,OverflowError,TypeError) as exc:
            issues.append(f"第{i+1}项 {name[:80]}：{exc}")
    return accepted,issues

def same_vertices(a,b,tol=1e-6):
    a=tuple(a.legacy_points or a.corners())
    b=tuple(b.legacy_points or b.corners())
    if len(a)!=len(b):
        return False
    return any(all(math.dist(p,seq[(i+j)%len(seq)])<=tol for i,p in enumerate(a))
               for seq in (b,b[::-1]) for j,q in enumerate(seq) if math.dist(a[0],q)<=tol)

def merge_reviewed(existing,incoming,info):
    """Idempotent for exact source file and transform. Never overwrite edits."""
    result=list(existing)
    ids={r.uid:r for r in result}
    for r in incoming:
        if not r.legacy_source or not fits(r,info):
            raise ValueError("invalid historical exclusion")
        if r.exchange_uid:
            matches=[old for old in result if r.exchange_uid in (old.uid,old.exchange_uid)]
            if matches:
                if len(matches)!=1 or not same_vertices(matches[0],r,tol=1.0):
                    raise ValueError("交换标注ID匹配但坐标冲突；请核对，未覆盖")
                old=matches[0]
                if (r.group,r.note)!=(old.group,old.note) or r.label not in (old.label,"ROI "+old.uid[:8]):
                    raise ValueError("交换标注ID匹配但文字属性冲突；未覆盖本地标注")
                continue
        if r.uid in ids:
            old=ids[r.uid]
            if not same_vertices(old,r) or old.corners()!=r.corners():
                raise ValueError("同一历史标注已存在，但坐标变换不同；未覆盖")
            continue
        # Unknown external identity: do not silently discard a distinct historical note.
        matches=[old for old in result if same_vertices(old,r)]
        if matches and any((old.group,old.label,old.note)==(r.group,r.label,r.note) for old in matches):
            continue
        result.append(r)
        ids[r.uid]=r
    if len(result)>500:
        raise ValueError("合并后超出500个ROI上限")
    return result
