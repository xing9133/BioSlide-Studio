"""Bridge to the existing image-layout assay-matrix v1 project format.
Only previously exported display PNGs; no ROI selection, re-rendering or resampling.
"""
from pathlib import Path
import base64
import hashlib
import io
import json
import re
import shutil
import tempfile
from PIL import Image

MAX_META=32*1024*1024
MAX_IMAGE_BYTES=64*1024*1024
MAX_TOTAL_BYTES=128*1024*1024
MAX_FIELDS=5000
REFERENCE="06cedea5ad37ea16e5162fcf9939a4a690862aab"

def read_json(path):
    with Path(path).open("rb") as f:raw=f.read(MAX_META+1)
    if len(raw)>MAX_META:raise ValueError("导出清单过大")
    return json.loads(raw)

def resolve(root,relative):
    root=Path(root).resolve()
    if not isinstance(relative,str) or not relative or len(relative)>2048 or Path(relative).is_absolute():
        raise ValueError("无效相对路径")
    p=(root/relative).resolve()
    if not p.is_relative_to(root) or not p.is_file():raise ValueError("导出文件不存在或越界")
    return p

def batch_manifests(path):
    path=Path(path).resolve()
    m=read_json(path)
    records=m.get("records")
    if m.get("version")!=1 or not isinstance(records,list) or not 1<=len(records)<=500:raise ValueError("无效ROI批次")
    return [resolve(path.parent,x["manifest"]) for x in records]

def list_bundles(folder):
    root=Path(folder).resolve()
    if (root/"multi_slide_manifest.json").is_file():
        m=read_json(resolve(root,"multi_slide_manifest.json"))
        if m.get("format")!="bioslide-multi-slide-export" or m.get("version")!=1 or not isinstance(m.get("records"),list) or not 1<=len(m["records"])<=500:
            raise ValueError("无效跨切片导出清单")
        paths=[]
        for row in m["records"]:
            paths.extend(batch_manifests(resolve(root,row["manifest"])))
            if len(paths)>MAX_FIELDS:raise ValueError("ROI数量超出范围")
    elif (root/"batch_manifest.json").is_file():
        paths=batch_manifests(resolve(root,"batch_manifest.json"))
    elif (root/"manifest.json").is_file():
        paths=[resolve(root,"manifest.json")]
    else:raise ValueError("请选择BioSlide已导出的单ROI、批次或跨切片目录")
    if len(set(paths))!=len(paths):raise ValueError("重复导出清单")
    if not all(p.is_relative_to(root) for p in paths):raise ValueError("清单越界")
    return paths

def inspect_bundle(path,mode):
    path=Path(path).resolve()
    m=read_json(path)
    if m.get("version")!=1 or not isinstance(m.get("roi"),dict):raise ValueError("未知ROI清单")
    roi=m["roi"];uid=roi.get("uid")
    if not isinstance(uid,str) or not re.fullmatch(r"[0-9a-f]{32}",uid) or roi.get("legacy_source"):
        raise ValueError("无效或历史保护ROI")
    if not isinstance(m.get("source"),str):raise ValueError("缺少切片来源")
    w,h=roi["width"],roi["height"]
    if type(w) is not int or type(h) is not int or min(w,h)<1 or w*h>16_000_000:raise ValueError("无效显示图尺寸")
    records=m["files"]
    if not isinstance(records,list) or len(records)>256:raise ValueError("无效图像清单")
    display=[f for f in records if f.get("kind")=="display_rgb8"]
    by_name={f["file"]:f for f in display}
    if len(by_name)!=len(display):raise ValueError("重复显示图记录")
    if mode=="if":
        aliases=m["channel_aliases"]
        if not isinstance(aliases,list) or not 1<=len(aliases)<=11 or len(set(aliases+["Merge"]))!=len(aliases)+1:
            raise ValueError("荧光通道标注无效或过多")
        if m.get("fluorescence_styles") is None:raise ValueError("该ROI未导出荧光Merge模式")
        wanted=[(label,f"display_C{i+1:02d}.png",[i]) for i,label in enumerate(aliases)]
        enabled=[i for i,s in enumerate(m["fluorescence_styles"]) if s["enabled"]]
        if not enabled:raise ValueError("Merge没有开启的通道")
        wanted.append(("Merge","display_Merge.png",enabled))
    elif mode=="ihc":
        wanted=[("RGB","display_RGB.png",[0,1,2])]
    else:raise ValueError("请选择荧光或明场")
    images=[]
    for col,name,indices in wanted:
        if name not in by_name or by_name[name].get("channels")!=indices:
            raise ValueError("缺少对应PNG展示图或通道不一致："+name)
        p=resolve(path.parent,name)
        images.append({"column":col,"path":p,"record":by_name[name]})
    return {"manifest":m,"manifest_path":path,"images":images}

def row_label(bundle):
    r=bundle["manifest"]["roi"]
    group=" ".join(str(r.get("group","")).split()) or "未分组"
    label=" ".join(str(r.get("label","")).split())
    return (group[:70]+(" · "+label[:60] if label else "")+" · "+r["uid"][:8])

def _matrix_key(row,col):
    # JSON.stringify equivalent for the key format used by matrix.html.
    return json.dumps([row,col],ensure_ascii=False,separators=(",",":"))

def build_project(paths,destination,*,mode,labels=None):
    paths=list(paths);dst=Path(destination)
    if dst.exists():raise FileExistsError(str(dst))
    if not 1<=len(paths)<=12 or len({Path(p).resolve() for p in paths})!=len(paths):raise ValueError("每个组图工程请选择1–12个不同ROI")
    bundles=[inspect_bundle(p,mode) for p in paths]
    rows=list(labels) if labels is not None else [row_label(b) for b in bundles]
    if len(rows)!=len(bundles) or len(set(rows))!=len(rows) or any(not isinstance(x,str) or not x.strip() or len(x)>160 or "\n" in x or "\r" in x for x in rows):
        raise ValueError("行标注须非空且唯一")
    cols=[i["column"] for i in bundles[0]["images"]]
    if len(rows)*len(cols)>96:raise ValueError("矩阵最多96格，请分成多个工程")
    identity=set()
    for b in bundles:
        m=b["manifest"]
        k=(m["source"],m.get("series"),m.get("z"),m.get("t"),m["roi"]["uid"])
        if k in identity:raise ValueError("同一切片ROI重复；请选择一次导出版本")
        identity.add(k)
        if [i["column"] for i in b["images"]]!=cols or [i["record"]["channels"] for i in b["images"]]!=[i["record"]["channels"] for i in bundles[0]["images"]]:
            raise ValueError("通道角色、顺序或Merge组成不同，请分开组图")
    sources=[];provenance=[];cells={};total=0
    for ri,(row,b) in enumerate(zip(rows,bundles),1):
        m=b["manifest"];roi=m["roi"]
        manifest_sha=hashlib.sha256(b["manifest_path"].read_bytes()).hexdigest()
        for ci,i in enumerate(b["images"],1):
            p=i["path"]
            size=p.stat().st_size
            if size>MAX_IMAGE_BYTES or total+size>MAX_TOTAL_BYTES:raise ValueError("图像总量超过128 MiB，请拆分工程")
            with p.open("rb") as f:raw=f.read(MAX_IMAGE_BYTES+1)
            if len(raw)!=size:raise ValueError("图像读取期间变化")
            total+=len(raw)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format!="PNG" or im.mode!="RGB" or im.size!=(roi["width"],roi["height"]) or getattr(im,"n_frames",1)!=1:
                    raise ValueError("PNG尺寸或格式与清单不符")
                im.verify()
            digest=hashlib.sha256(raw).hexdigest()
            recorded=i["record"].get("sha256")
            if recorded is not None and recorded!=digest:
                raise ValueError("展示图与原始导出SHA256不一致："+p.name)
            aid=f"matrix-bioslide-{ri:02d}-{ci:02d}-{roi['uid']}"
            name=f"R{ri:02d}_C{ci:02d}_{roi['uid'][:8]}.png"
            sources.append({"id":aid,"name":name,"mime":"image/png","data":"data:image/png;base64,"+base64.b64encode(raw).decode("ascii"),"sha256":digest,"recipe":None})
            cells[_matrix_key(row,i["column"])]=aid
            provenance.append({"id":aid,"row":row,"column":i["column"],"sha256":digest,
                    "display_png":str(p),"export_manifest":str(b["manifest_path"]),
                    "export_manifest_sha256":manifest_sha,"source":m["source"],"roi":roi,
                    "source_format":m.get("source_format"),"series":m.get("series"),"z":m.get("z"),"t":m.get("t"),
                    "source_corners":m.get("source_corners"),"pixel_size_xy_um":m.get("pixel_size_xy_um"),
                    "output_axis_um":m.get("output_axis_um"),"resampling":m.get("resampling"),
                    "channel_aliases":m.get("channel_aliases"),"source_channels":m.get("channels"),
                    "fluorescence_styles":m.get("fluorescence_styles"),"brightfield_style":m.get("brightfield_style"),
                    "display_record":i["record"],"biological_replicate":None})
    project={"format":"assay-matrix","version":1,"template":mode,"rows":rows,"cols":cols,"cells":cells,"cellOpts":{},
             "settings":{"width":180,"gap":2,"ratio":1,"font":8,"fit":"contain","letter":"A",
                         "scaleOn":False,"panelAuto":False,"hideRowLabels":False,"hideColLabels":False,
                         "targetDpi":300,"plotFont":"","plotPt":None,"insetLines":False,"pixel":0,"bar":0},
             "sources":sources}
    temp=Path(tempfile.mkdtemp(prefix=".bioslide-figure-",dir=dst.parent))
    try:
        pp=temp/"assay-matrix.json"
        pp.write_text(json.dumps(project,ensure_ascii=False,separators=(",",":"),allow_nan=False),encoding="utf-8")
        meta={"format":"bioslide-image-layout-handoff","version":1,"image_layout_revision":REFERENCE,
              "project_sha256":hashlib.sha256(pp.read_bytes()).hexdigest(),
              "sources":provenance,"display_only":True,"scale_overlay_enabled":False,
              "limitations":"Hashes describe PNG bytes at handoff; new exports also verify recorded SHA256, while older exports may lack it. Keep this separate source mapping when resaving matrix. No biological replicate inference."}
        (temp/"bioslide-sources.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        (temp/"README.txt").write_text("在 image-layout 的实验矩阵工作台选择打开工程，载入 assay-matrix.json。\n核对行列、调色一致性及原有比例尺；图像完整显示，不自动裁剪。\n保留 bioslide-sources.json，通过素材ID追溯ROI。重新保存组图时此独立清单不会自动嵌入。\n仅展示图，不作为原始强度分析数据。\n",encoding="utf-8")
        if dst.exists():raise FileExistsError(str(dst))
        temp.rename(dst)
        return {"rows":rows,"cols":cols,"images":len(sources)}
    finally:
        if temp.exists():shutil.rmtree(temp)
