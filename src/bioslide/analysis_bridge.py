"""Explicit, local, source-preserving handoff to independent analysis workstations.

No automatic analysis, engine fallback, biological replicate inference, or cloud upload.
"""
from pathlib import Path
from dataclasses import asdict
import hashlib
import json
import shutil
import tempfile
import numpy as np
from PIL import Image
from .reader import Region
from .roi import native_region
from .roi_archive import source_signature
from .roi_export import write_native,check_cancel,channel_aliases,TILE,verify_source

ENGINES={
    "quant-pro":{"name":"BioImage Quant Pro","repository":"xing9133/BioImage-Quant-Pro",
                 "reference_revision":"19249ebcd06522d285fa384098a427cf8ae80dc6",
                 "max_pixels":16_000_000},
    "adaptive-lab":{"name":"BioImage Adaptive Lab","repository":"xing9133/BioImage-Adaptive-Lab",
                 "reference_revision":"4deec333e9d90b6bd2b049e216c0474aeaa688ed",
                 "max_pixels":4_000_000},
}
MODES=("native-yx","decoded-rgb8")

def sha256_file(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()

def validate(reader,rois,engine,mode,aliases=None):
    if engine not in ENGINES or mode not in MODES:
        raise ValueError("必须明确选择分析工作站与输入模式")
    if not 1<=len(rois)<=500 or len({r.uid for r in rois})!=len(rois):
        raise ValueError("无效ROI选择")
    names=tuple(n.lower() for n in reader.info.channels)
    dtype=np.dtype(reader.info.dtype)
    decoded=getattr(reader,"pixel_semantics","").startswith("decoded-rgba")
    if mode=="native-yx":
        if decoded or names[:3]==("red","green","blue") or dtype.kind!="u" or dtype.itemsize not in (1,2):
            raise ValueError("原始荧光入口仅允许非解码RGB的8/16-bit无符号原始通道")
    elif names[:3]!=("red","green","blue") or dtype!=np.dtype("uint8"):
        raise ValueError("RGB入口仅接收已明确标识的8-bit RGB原图；不自动合成伪彩色")
    if decoded and names!=("red","green","blue","alpha"):
        raise ValueError("未知解码RGB通道结构")
    if len(names)>64:
        raise ValueError("通道数超过交接上限")
    labels=channel_aliases(reader.info,aliases)
    for r in rois:
        if r.legacy_source:
            raise ValueError("历史保护区不可用于新的定量交接")
        native_region(r,reader.info)
        if r.width*r.height>ENGINES[engine]["max_pixels"]:
            raise ValueError(f"ROI超过当前交接预算 {ENGINES[engine]['max_pixels']} px；不自动缩小")
    return labels

def write_rgb(reader,roi,path,cancel):
    """Copy RGB8 without LUT, gamma, annotations, alpha compositing or resampling."""
    r=native_region(roi,reader.info)
    has_alpha=tuple(n.lower() for n in reader.info.channels[:4])==("red","green","blue","alpha")
    out=np.empty((r.height,r.width,3),np.uint8)
    for y in range(0,r.height,TILE):
        for x in range(0,r.width,TILE):
            check_cancel(cancel)
            w,h=min(TILE,r.width-x),min(TILE,r.height-y)
            a=reader.read_region(Region(0,r.x+x,r.y+y,w,h),(0,1,2,3) if has_alpha else (0,1,2))
            if has_alpha and not np.all(a[3]==255):
                raise ValueError("RGB区域含透明/缺失像素，请选择完整组织区域；不自动填补")
            out[y:y+h,x:x+w]=a[:3].transpose(1,2,0)
    Image.fromarray(out).save(path,format="PNG")

def prepare_handoff(reader,rois,destination,*,source,engine,mode,aliases=None,cancel=None,progress=None,expected_source=None):
    rois=tuple(rois)
    dst=Path(destination)
    if dst.exists():
        raise FileExistsError(str(dst))
    aliases=validate(reader,rois,engine,mode,aliases)
    sig=source_signature(source,reader)
    verify_source(source,reader,expected_source)
    check_cancel(cancel)
    temp=Path(tempfile.mkdtemp(prefix=".bioslide-analysis-",dir=dst.parent))
    records=[]
    try:
        for i,r in enumerate(rois,1):
            check_cancel(cancel)
            folder=f"field_{i:03d}_{r.uid}"
            local=temp/folder
            local.mkdir()
            files=[]
            if mode=="native-yx":
                for c,name in enumerate(reader.info.channels):
                    check_cancel(cancel)
                    p=local/f"C{c+1:02d}.tif"
                    write_native(p,reader,r,c,cancel=cancel)
                    files.append({"path":folder+"/"+p.name,"channel":c,"source_name":name,
                                  "alias":aliases[c],"axes":"YX","dtype":np.dtype(reader.info.dtype).name,
                                  "sha256":sha256_file(p),"bytes":p.stat().st_size})
            else:
                p=local/"RGB.png"
                write_rgb(reader,r,p,cancel)
                files.append({"path":folder+"/"+p.name,"channels":[0,1,2],"axes":"YXS","dtype":"uint8",
                              "sha256":sha256_file(p),"bytes":p.stat().st_size})
            records.append({"field_id":r.uid,"group":r.group,"label":r.label,"note":r.note,
                            "biological_replicate":None,"roi":asdict(r),"files":files})
            if progress is not None:
                progress(i,len(rois))
        check_cancel(cancel)
        info=reader.info
        metadata={"format":"bioslide-analysis-handoff","version":1,
                  "engine":engine,"engine_reference":ENGINES[engine],"input_mode":mode,
                  "source":sig,"pixel_semantics":getattr(reader,"pixel_semantics","reader-native"),
                  "source_format":info.source_format,"level":0,
                  "pixel_size_xy_um":[info.pixel_size_x_um,info.pixel_size_y_um],
                  "display_adjustment_applied":False,"resampling":"none",
                  "analysis_performed":False,"requires_manual_assay_parameters_and_replicate_mapping":True,
                  "channel_aliases":list(aliases),"fields":records}
        (temp/"handoff.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        guide=(
            "目标工作站："+ENGINES[engine]["name"]+"\n"
            "本目录是本机图像交接包，不是分析结果或已验证任务。\n"
            "原始荧光：逐视野明确选择C01/C02等YX TIFF及对应标志物；不要用显示Merge做原始MFI。\n"
            "RGB：RGB.png是未调色RGB8输入；解码RGB不是原始荧光。\n"
            "依据handoff.json核对组别、通道、校准和ROI来源；每个视野不等于独立生物学重复。\n"
            "在目标软件手动选择实验及算法、阈值和独立重复。未校准或X/Y不一致时不要填入单一物理像素尺度。\n"
            "不自动启动分析、不上传、不将不同算法结果合并。\n")
        (temp/"IMPORT_GUIDE.txt").write_text(guide,encoding="utf-8")
        check_cancel(cancel)
        verify_source(source,reader,sig)
        if dst.exists():
            raise FileExistsError(str(dst))
        temp.rename(dst)
        return metadata
    finally:
        if temp.exists():
            shutil.rmtree(temp)

def verify_handoff(root):
    """Read-only file integrity check; not verification of biological validity."""
    root=Path(root).resolve()
    with (root/"handoff.json").open("rb") as f:
        raw=f.read(32*1024*1024+1)
    if len(raw)>32*1024*1024:
        raise ValueError("交接清单超出限制")
    m=json.loads(raw)
    if m.get("format")!="bioslide-analysis-handoff" or m.get("version")!=1 or m.get("engine") not in ENGINES or m.get("input_mode") not in MODES or m.get("analysis_performed") is not False:
        raise ValueError("未知交接清单")
    fields=m["fields"]
    if not isinstance(fields,list) or not 1<=len(fields)<=500:
        raise ValueError("交接视野数无效")
    seen=set()
    for field in fields:
        files=field["files"]
        if not isinstance(files,list) or not 1<=len(files)<=64:
            raise ValueError("交接文件数无效")
        for record in files:
            rel=Path(record["path"])
            p=(root/rel).resolve()
            if rel.is_absolute() or not p.is_relative_to(root) or p in seen or not p.is_file() or p.stat().st_size!=record["bytes"] or sha256_file(p)!=record["sha256"]:
                raise ValueError("交接文件缺失、重复、越界或哈希不一致")
            seen.add(p)
    return m
