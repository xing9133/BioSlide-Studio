"""Read-only legacy annotation candidate discovery and reviewed import.
No proprietary binary decoding or implicit coordinate alignment.
"""
from pathlib import Path
import hashlib
import math
import re
import xml.etree.ElementTree as ET
import uuid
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
            same_vendor_object = (old.legacy_kind == r.legacy_kind == 'CaseViewer MRXS polygon'
                    or (old.legacy_kind == r.legacy_kind == 'OlyVIA polygon'
                        and old.legacy_source.rsplit(':',1)[0] == r.legacy_source.rsplit(':',1)[0]))
            changed = (not same_vertices(old,r) or old.corners()!=r.corners()
                       or (same_vendor_object and (old.label,old.note,old.legacy_name)!=(r.label,r.note,r.legacy_name)))
            if changed:
                if same_vendor_object:
                    from dataclasses import replace
                    updated=replace(r,uid=old.uid,export_count=old.export_count)
                    result[result.index(old)]=updated
                    ids[old.uid]=updated
                    continue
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


def read_mrxs_caseviewer(path,info):
    """Read the embedded polygon subset found in MIRAX DataNNNN.dat files.

    CaseViewer stores these annotations as XML records inside the companion
    data directory. We only read ``slide_flag`` + ``SimpleBookmark`` +
    ``polygon_data`` records; all imported ROIs remain protected history.
    """
    path=Path(path)
    if path.suffix.lower()!='.mrxs':
        raise ValueError('expected an MRXS slide')
    from .mrxs_bundle import _plain,MAX_FILES
    import os,stat
    side=path.with_suffix('')
    _plain(path,'file');_plain(side,'dir')
    files=sorted(side.glob('Data*.dat'),key=lambda p:p.name.casefold())
    if len(files)>MAX_FILES:
        raise ValueError('too many MRXS data files to scan')
    accepted=[];issues=[];seen_uids=set();seen_records=set()
    marker=b'<slide_flag_data'

    def record_at(file,offset):
        base=max(0,offset-65536)
        with file.open('rb') as stream:
            stream.seek(base);prefix=stream.read(offset-base)
            start=prefix.rfind(b'<data')
            while start>=0 and start+5<len(prefix) and prefix[start+5:start+6] not in (b'>',b' ',b'\t',b'\r',b'\n'):
                start=prefix.rfind(b'<data',0,start)
            # MIRAX files also include an XML schema header before their data
            # records. A slide_flag_data marker in that header is not an ROI.
            if start<0:return None
            absolute=base+start;stream.seek(absolute);blob=stream.read(8*1024*1024+1)
        end=blob.find(b'</data>')
        if end<0 or end>8*1024*1024:raise ValueError('embedded XML record exceeds limit')
        raw=blob[:end+7]
        if re.search(br'<!\s*(DOCTYPE|ENTITY)',raw.replace(b'\x00',b''),re.I):
            raise ValueError('DTD/entity declarations are not supported')
        return absolute,ET.fromstring(raw)

    for file in files:
        try:
            _plain(file,'file')
            with file.open('rb') as stream:
                carry=b'';position=0;last=-1
                while True:
                    chunk=stream.read(1024*1024)
                    if not chunk:break
                    data=carry+chunk;base=position-len(carry);cursor=0
                    while True:
                        found=data.find(marker,cursor)
                        if found<0:break
                        absolute=base+found;cursor=found+len(marker)
                        if absolute<=last:continue
                        last=absolute
                        try:
                            parsed=record_at(file,absolute)
                            if parsed is None:continue
                            record_offset,root=parsed
                            if record_offset in seen_records:continue
                            seen_records.add(record_offset)
                            for container in root.iter():
                                if container.tag.rsplit('}',1)[-1].casefold()!='slide_flag_data':continue
                                children=list(container)
                                for index,node in enumerate(children):
                                    if node.tag.rsplit('}',1)[-1].casefold()!='slide_flag':continue
                                    tail=children[index+1:]
                                    following=[]
                                    for sibling in tail:
                                        if sibling.tag.rsplit('}',1)[-1].casefold()=='slide_flag':break
                                        following.append(sibling)
                                    bookmark=next((e for e in following if e.tag.rsplit('}',1)[-1].casefold()=='simplebookmark'),None)
                                    polygon=next((e for e in following if e.tag.rsplit('}',1)[-1].casefold()=='polygon_data'),None)
                                    if bookmark is None or polygon is None:
                                        issues.append(f'{file.name}@{record_offset}: unsupported CaseViewer annotation')
                                        continue
                                    points_node=next((e for e in polygon.iter() if e.tag.rsplit('}',1)[-1].casefold()=='polygon_points'),None)
                                    point_nodes=[e for e in polygon.iter() if e.tag.rsplit('}',1)[-1].casefold()=='polygon_point']
                                    declared=int(points_node.attrib.get('polypointcount','-1')) if points_node is not None else -1
                                    if not 4<=declared<=4097 or len(point_nodes)!=declared:
                                        issues.append(f'{file.name}@{record_offset}: invalid polygon vertex count')
                                        continue
                                    pts=[]
                                    for point in point_nodes:
                                        pts.append((float(point.attrib['polypointX']),float(point.attrib['polypointY'])))
                                    if pts[0]==pts[-1]:pts.pop()
                                    if len(pts)<3 or any(not math.isfinite(x) or not math.isfinite(y) for x,y in pts):
                                        issues.append(f'{file.name}@{record_offset}: invalid polygon coordinates')
                                        continue
                                    area=abs(sum(pts[i][0]*pts[(i+1)%len(pts)][1]-pts[(i+1)%len(pts)][0]*pts[i][1] for i in range(len(pts))))/2
                                    if area<=0:
                                        issues.append(f'{file.name}@{record_offset}: zero-area polygon')
                                        continue
                                    x0,y0=math.floor(min(x for x,y in pts)),math.floor(min(y for x,y in pts))
                                    x1,y1=math.ceil(max(x for x,y in pts)),math.ceil(max(y for x,y in pts))
                                    if x1<=x0 or y1<=y0:
                                        issues.append(f'{file.name}@{record_offset}: invalid polygon bounds')
                                        continue
                                    caption=bookmark.attrib.get('Caption','')
                                    desc=bookmark.attrib.get('Desc','')
                                    object_id=node.attrib.get('ObjectGUID','').strip('{}')
                                    try:uid=uuid.UUID(object_id).hex
                                    except (ValueError,AttributeError):
                                        shape=repr((caption,pts)).encode('utf-8')
                                        uid=hashlib.sha256(file.name.encode()+str(record_offset).encode()+shape).hexdigest()[:32]
                                    if uid in seen_uids:
                                        issues.append(f'{file.name}@{record_offset}: duplicate annotation identity')
                                        continue
                                    roi=ROI((x0+x1)/2,(y0+y1)/2,x1-x0,y1-y0,0.,
                                            label=caption[:120],note=desc[:500],uid=uid,
                                            legacy_source=f'CaseViewer MRXS:{path.name}:{file.name}:{record_offset}',
                                            legacy_name=caption[:2048],legacy_kind='CaseViewer MRXS polygon',
                                            legacy_points=tuple(pts))
                                    if not fits(roi,info):
                                        issues.append(f'{file.name}@{record_offset}: annotation lies outside slide bounds')
                                        continue
                                    accepted.append(roi);seen_uids.add(uid)
                                    if len(accepted)>MAX_ROWS:raise ValueError('too many embedded annotations')
                        except (OSError,ValueError,KeyError,TypeError,ET.ParseError) as exc:
                            issues.append(f'{file.name}@{absolute}: {exc}')
                    overlap=len(marker)-1
                    carry=data[-overlap:] if len(data)>=overlap else data
                    position+=len(chunk)
        except (OSError,ValueError) as exc:
            issues.append(f'{file.name}: {exc}')
    return accepted,issues
