"""Experimental local SSI v1 client, based on vendor public OpenAPI.
No automatic vendor binary editing, no original-slide writes, no delete annotations.
"""
from contextlib import contextmanager
from pathlib import Path
import argparse
import json
import math
import shutil
import sys
from urllib.parse import quote,urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from uuid import UUID
from .annotation_exchange import _read,_write,geometry
from .roi import ROI
from .reader import Level,SlideInfo
from .roi_archive import group_color

PREFIX="/api/simpleslideinterface/v1"
LIMIT=32*1024*1024

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class SSIClient:
    def __init__(self,base_url,timeout=30):
        u=urlsplit(base_url)
        if u.scheme!="http" or u.hostname not in ("127.0.0.1","::1") or u.username or u.password or u.path not in ("","/") or u.query or u.fragment or not u.port:
            raise ValueError("仅支持明确端口的本机HTTP SSI，如 http://127.0.0.1:端口")
        self.base=base_url.rstrip("/")
        self.timeout=timeout
        self.opener=build_opener(ProxyHandler({}),NoRedirect())

    def request(self,method,path,body=None):
        data=None if body is None else json.dumps(body,ensure_ascii=False,allow_nan=False).encode("utf-8")
        if data is not None and len(data)>LIMIT:
            raise ValueError("SSI request too large")
        req=Request(self.base+PREFIX+path,data=data,method=method,
                    headers={"Accept":"application/json","Content-Type":"application/json; charset=utf-8"})
        with self.opener.open(req,timeout=self.timeout) as res:
            raw=res.read(LIMIT+1)
        if len(raw)>LIMIT:
            raise ValueError("SSI response too large")
        return json.loads(raw) if raw.strip() else None

    def version(self):
        return self.request("GET","/common/version")

    @contextmanager
    def slide(self,path,readonly=True):
        token=self.request("POST","/slide/open/local/"+quote(str(Path(path).resolve()),safe="")+
                           "?readonly="+("true" if readonly else "false"))
        token=str(UUID(token))
        try:
            yield token
        finally:
            self.request("DELETE",f"/slide/{token}/close")

    def properties(self,token):
        result=self.request("GET",f"/slide/{token}/base_properties")
        if not isinstance(result,dict) or any(type(result.get(k)) is not int or result[k]<=0 for k in ("Width","Height")):
            raise ValueError("SSI returned invalid dimensions")
        return result

    def annotations(self,token):
        result=self.request("GET",f"/slide/{token}/annotations")
        if isinstance(result,str):
            result=json.loads(result)
        if not isinstance(result,dict) or result.get("type")!="FeatureCollection" or not isinstance(result.get("features"),list):
            raise ValueError("SSI returned invalid annotation collection")
        return result

    def insert(self,token,payload):
        # Never retry a mutation on timeout; server may already have committed.
        result=self.request("POST",f"/slide/{token}/annotations",payload)
        if not isinstance(result,list) or len(result)!=len(payload["features"]):
            raise ValueError("SSI returned unexpected insertion receipt")
        ids=[str(UUID(i)) for i in result]
        if len(set(ids))!=len(ids):
            raise ValueError("SSI returned duplicate GUIDs")
        return ids

def ssi_feature(roi):
    if roi.legacy_source:
        raise ValueError("历史保护区不是待写入的新标注")
    p=list(roi.corners())
    color=group_color(roi.group).lstrip("#")
    caption=roi.label or "ROI "+roi.uid[:8]
    if roi.group:
        caption=roi.group+" | "+caption
    description=roi.note+"\n[BioSlide ROI "+roi.uid+"]"
    return {"type":"Feature","geometry":{"type":"Polygon","coordinates":[[list(q) for q in p+[p[0]]]]},
            "properties":{"Caption":caption,"Description":description,
                          "LineColor":dict(zip(("Red","Green","Blue"),[int(color[i:i+2],16) for i in (0,2,4)]))}}

def polygon_points(feature):
    g=feature.get("geometry") or {}
    rings=g.get("coordinates")
    if g.get("type")!="Polygon" or not isinstance(rings,list) or len(rings)!=1:
        return None
    ring=rings[0]
    if not isinstance(ring,list) or not 4<=len(ring)<=4097:
        return None
    if any(not isinstance(p,(list,tuple)) or len(p)!=2 or any(type(x) not in (int,float) or not math.isfinite(x) for x in p) for p in ring):
        return None
    if tuple(ring[0])!=tuple(ring[-1]):
        return None
    return tuple(tuple(p) for p in ring[:-1])

def polygon_error(a,b):
    a,b=polygon_points(a),polygon_points(b)
    if a is None or b is None or len(a)!=len(b):
        return math.inf
    # Compare closed polygons modulo cyclic start and direction, not bbox only.
    best=math.inf
    for seq in (b,b[::-1]):
        for j,p in enumerate(seq):
            if math.dist(a[0],p)>best:
                continue
            error=max(math.dist(q,seq[(i+j)%len(seq)]) for i,q in enumerate(a))
            best=min(best,error)
    return best

def same_properties(a,b):
    a,b=a.get("properties") or {},b.get("properties") or {}
    return all(a.get(k)==b.get(k) for k in ("Caption","Description","LineColor"))

def _by_id(collection):
    rows={}
    for feature in collection["features"]:
        key=str(UUID(feature["id"]))
        if key in rows:
            raise ValueError("duplicate SSI annotation ID")
        rows[key]=feature
    return rows

def plan_insert(rois,existing):
    """Abort suspicious duplicates, skip exact already-written marked features."""
    result=[]
    for roi in rois:
        if roi.legacy_source:
            continue
        f=ssi_feature(roi)
        marker="[BioSlide ROI "+roi.uid+"]"
        hits=[x for x in existing["features"] if marker in str((x.get("properties") or {}).get("Description",""))]
        if hits:
            if len(hits)!=1 or polygon_error(f,hits[0])>1e-6 or not same_properties(f,hits[0]):
                raise ValueError("同一BioSlide ID已存在但位置或属性不一致；不自动覆盖")
            continue
        if any(polygon_error(f,x)<=1e-6 for x in existing["features"]+result):
            raise ValueError("存在几何重复标注；请核对后再迁移")
        result.append(f)
    return {"type":"FeatureCollection","features":result}

def verify_insert(before,after,payload,ids,tolerance=1.0):
    old,new=_by_id(before),_by_id(after)
    changed=[i for i,f in old.items() if i not in new or new[i]!=f]
    rows=[]
    for expected,i in zip(payload["features"],ids,strict=True):
        actual=new.get(i)
        err=polygon_error(expected,actual) if actual is not None else math.inf
        props=actual is not None and same_properties(expected,actual)
        rows.append({"guid":i,"max_vertex_error_px":err if math.isfinite(err) else None,
                     "properties_match":props,"within_tolerance":err<=tolerance})
    unexpected=sorted(set(new)-set(old)-set(ids))
    return {"verified":not changed and not unexpected and not (set(old)&set(ids)) and all(r["properties_match"] and r["within_tolerance"] for r in rows),
            "tolerance_px":tolerance,"existing_changed":changed,"unexpected_new_ids":unexpected,"inserted":rows}

def load_source_backup(path,source):
    data=_read(path)
    if data.get("format")!="bioslide-rois" or data["archive"].get("version")!=1:
        raise ValueError("需要完整BioSlide标注备份")
    rec=data["archive"]
    sig=rec["source"]
    stat=source.stat()
    if Path(sig["path"]).resolve()!=source or sig["size"]!=stat.st_size or sig["mtime_ns"]!=stat.st_mtime_ns:
        raise ValueError("备份与原始MRXS路径、大小或修改时间不匹配")
    from .mrxs_bundle import fingerprint
    if sig.get("bundle")!=fingerprint(source):
        raise ValueError("MRXS备份缺少新版配套目录指纹或数据已变化；拒绝写回")
    info=SlideInfo((Level(sig["width"],sig["height"]),),tuple(sig["channels"]),sig["dtype"],
                   sig["pixel_size_x_um"],sig["pixel_size_y_um"])
    rois=[ROI(**r) for r in rec["rois"]]
    geometry(rois,info)
    return info,rois

def copy_slide(source,destination):
    if source.suffix.lower()!=".mrxs" or not source.is_file():
        raise ValueError("仅支持本地MRXS文件")
    from .mrxs_bundle import fingerprint
    before=fingerprint(source)
    side=source.with_suffix("")
    if destination.exists() or source.parent==destination or side in destination.parents:
        raise ValueError("目标必须是全新的独立目录")
    destination.mkdir(parents=False)
    shutil.copy2(source,destination/source.name)
    shutil.copytree(side,destination/side.name)
    if fingerprint(source)!=before or fingerprint(destination/source.name)!=before:
        raise ValueError("MRXS复制前后配套目录指纹不一致；保留副本供核对，不写入")
    return destination/source.name

def fetch_history(client,source):
    with client.slide(source,readonly=True) as token:
        props=client.properties(token)
        obj=client.annotations(token)
    # SSI coordinate origin is not inferred from dimensions; manual review required.
    obj["bioslide_ssi_image"]={"width":props["Width"],"height":props["Height"]}
    return obj

def read_history(client,source,output):
    if Path(output).exists():
        raise FileExistsError(str(output))
    _write(output,fetch_history(client,source))

def write_copy(client,source,backup,dest,*,confirmed=False):
    if not confirmed:
        raise ValueError("必须在原软件核对坐标后显式确认")
    source=Path(source).resolve()
    dest=Path(dest).resolve()
    info,rois=load_source_backup(backup,source)
    if not any(not r.legacy_source for r in rois):
        raise ValueError("没有待迁移的新ROI")
    copied=copy_slide(source,dest)
    # No writes to original; keep copied specimen and receipts even on failure.
    version=client.version()
    with client.slide(copied,readonly=False) as token:
        props=client.properties(token)
        lv=info.levels[0]
        if (props["Width"],props["Height"])!=(lv.width,lv.height):
            raise ValueError("SSI与BioSlide原始尺寸不同；拒绝写入，需进一步坐标校验")
        before=client.annotations(token)
        _write(dest/"ssi_before.geojson",before)
        payload=plan_insert(rois,before)
        _write(dest/"ssi_requested.geojson",payload)
        ids=client.insert(token,payload) if payload["features"] else []
        _write(dest/"ssi_inserted_ids.json",ids)
    # Reopen the copied slide read-only to check persistence, not just cached state.
    with client.slide(copied,readonly=True) as token:
        after=client.annotations(token)
    _write(dest/"ssi_after.geojson",after)
    report=verify_insert(before,after,payload,ids)
    report.update(ssi_version=version,source=str(source),copy=str(copied),
                  manual_viewer_check_required=True)
    _write(dest/"ssi_verification.json",report)
    if not report["verified"]:
        raise RuntimeError("复制切片回读校验不一致；保留副本与报告供人工复核")
    return report

def main():
    p=argparse.ArgumentParser(description="Experimental SSI v1 local annotation migration; no original writes.")
    p.add_argument("--url",required=True,help="explicit local SSI service URL")
    subs=p.add_subparsers(dest="command",required=True)
    read=subs.add_parser("read")
    read.add_argument("source")
    read.add_argument("output")
    write=subs.add_parser("write-copy")
    write.add_argument("source")
    write.add_argument("backup")
    write.add_argument("destination")
    write.add_argument("--confirm-reviewed-coordinates",action="store_true")
    args=p.parse_args()
    client=SSIClient(args.url)
    try:
        if args.command=="read":
            read_history(client,args.source,args.output)
        else:
            report=write_copy(client,args.source,args.backup,args.destination,confirmed=args.confirm_reviewed_coordinates)
            print(json.dumps(report,ensure_ascii=False,indent=2))
    except Exception as exc:
        print(f"SSI operation not completed: {exc}. Do not retry writes blindly; inspect copied specimen and receipts.",file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())
