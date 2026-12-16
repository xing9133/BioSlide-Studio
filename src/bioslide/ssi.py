"""Experimental local SSI v1 client, based on vendor public OpenAPI.
No automatic vendor binary editing, no original-slide writes, no delete annotations.
"""
from contextlib import contextmanager
from pathlib import Path
import argparse
import json
import math
import subprocess
import shutil
import sys
import time
from urllib.error import HTTPError,URLError
from urllib.parse import quote,urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from uuid import UUID
from .annotation_exchange import _read,_write,geometry
from .roi import ROI
from .reader import Level,SlideInfo
from .roi_archive import group_color

PREFIX="/api/simpleslideinterface/v1"
LIMIT=32*1024*1024
DEFAULT_URL="http://127.0.0.1:5120"
DEFAULT_SSI_EXE=Path(r"C:\Program Files\3DHISTECH\SimpleSlideInterface\Site\SSI.exe")

def connect_or_start(url=DEFAULT_URL,*,executable=DEFAULT_SSI_EXE,timeout=45.,poll_interval=.5,
                     popen=subprocess.Popen,sleep=time.sleep):
    """Connect to local SSI or start its installed GUI executable and await readiness."""
    client=SSIClient(url)
    try:
        client.version()
        return client
    except HTTPError:
        # A service answered, so do not start another SSI instance to mask it.
        raise
    except (URLError,ConnectionError,TimeoutError,OSError) as first_error:
        # This helper is called only by the explicit MRXS write-copy workflow.
        # Keep all process execution pinned to the known, installed vendor path.
        executable=Path(executable)
        if not executable.is_file():
            raise RuntimeError(f"SSI is not responding and its executable was not found: {executable}") from first_error
        popen([str(executable)],cwd=str(executable.parent),close_fds=True)
        deadline=time.monotonic()+timeout
        last_error=first_error
        while time.monotonic()<deadline:
            sleep(min(poll_interval,max(0.,deadline-time.monotonic())))
            try:
                client.version()
                return client
            except HTTPError:
                raise
            except (URLError,ConnectionError,TimeoutError,OSError) as exc:
                last_error=exc
        raise TimeoutError(f"SSI did not become ready at {url} within {timeout:g} seconds") from last_error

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

def _matching_legacy_anchor(rois,existing,width,height):
    """Return a unique, exact CaseViewer polygon match as coordinate evidence."""
    for roi in rois:
        points=tuple(roi.legacy_points)
        if not roi.legacy_source or len(points)<3:
            continue
        if any(x<0 or y<0 or x>width or y>height for x,y in points):
            continue
        caption=roi.legacy_name or roi.label
        ring=[list(p) for p in points]
        if ring[0]!=ring[-1]:
            ring.append(ring[0])
        expected={"type":"Feature","geometry":{"type":"Polygon","coordinates":[ring]},
                  "properties":{"Caption":caption}}
        matches=[f for f in existing.get("features",[])
                 if (f.get("properties") or {}).get("Caption")==caption
                 and polygon_error(expected,f)<=1e-6]
        if len(matches)==1:
            return {"caption":caption,"vertex_count":len(points)}
    return None

def _feature_fits_dimensions(feature,width,height):
    points=polygon_points(feature)
    return points is not None and all(0<=x<=width and 0<=y<=height for x,y in points)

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
        raise ValueError("\u5fc5\u987b\u5148\u5728\u539f\u8f6f\u4ef6\u4e2d\u6838\u5bf9\u5750\u6807\u5e76\u660e\u786e\u786e\u8ba4")
    source=Path(source).resolve()
    dest=Path(dest).resolve()
    info,rois=load_source_backup(backup,source)
    if not any(not r.legacy_source for r in rois):
        raise ValueError("\u6ca1\u6709\u5f85\u8fc1\u79fb\u7684\u65b0ROI")
    copied=copy_slide(source,dest)
    # No writes to original; keep copied specimen and receipts even on failure.
    version=client.version()
    with client.slide(copied,readonly=False) as token:
        props=client.properties(token)
        lv=info.levels[0]
        width,height=props["Width"],props["Height"]
        before=client.annotations(token)
        _write(dest/"ssi_before.geojson",before)
        payload=plan_insert(rois,before)
        dimension_match=(width,height)==(lv.width,lv.height)
        anchor=None
        if payload["features"]:
            if not all(_feature_fits_dimensions(f,width,height) for f in payload["features"]):
                raise ValueError("\u5f85\u5199\u5165ROI\u8d85\u51faSSI\u56fe\u50cf\u8fb9\u754c\uff1b\u62d2\u7edd\u5199\u5165")
            if not dimension_match:
                anchor=_matching_legacy_anchor(rois,before,width,height)
                if anchor is None:
                    raise ValueError("SSI\u4e0eBioSlide\u56fe\u50cf\u5c3a\u5bf8\u4e0d\u540c\uff0c\u4e14\u6ca1\u6709\u552f\u4e00\u7cbe\u786e\u5386\u53f2ROI\u5750\u6807\u951a\u70b9\uff1b\u62d2\u7edd\u5199\u5165")
        _write(dest/"ssi_requested.geojson",payload)
        ids=client.insert(token,payload) if payload["features"] else []
        _write(dest/"ssi_inserted_ids.json",ids)
    # Reopen the copied slide read-only to check persistence, not just cached state.
    with client.slide(copied,readonly=True) as token:
        after=client.annotations(token)
    _write(dest/"ssi_after.geojson",after)
    report=verify_insert(before,after,payload,ids)
    report.update(ssi_version=version,source=str(source),copy=str(copied),
                  manual_viewer_check_required=True,
                  bioslide_dimensions=[lv.width,lv.height],ssi_dimensions=[width,height],
                  coordinate_anchor=anchor)
    _write(dest/"ssi_verification.json",report)
    if not report["verified"]:
        raise RuntimeError("\u5f80\u8fd4\u6838\u9a8c\u5931\u8d25\uff1b\u91cd\u8bd5\u524d\u8bf7\u5148\u68c0\u67e5\u4fdd\u7559\u7684\u526f\u672c\u548c\u62a5\u544a")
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
