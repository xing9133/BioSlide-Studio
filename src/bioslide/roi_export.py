"""Bounded ROI export. Native TIFF and presentation derivatives stay separate."""
from dataclasses import asdict, dataclass
from pathlib import Path
import json
import hashlib
import math
import shutil
import tempfile
import numpy as np
import tifffile
from .reader import Region
from .roi import native_region, fits, axis_um, direction
from .fluorescence import default_styles, compose
from .display_recipe import adjust_rgb
from .roi_archive import source_signature

TILE=256
DISPLAY_MAX_PIXELS=16_000_000

class ExportCancelled(RuntimeError):
    """Cooperative cancellation before publication."""


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise ExportCancelled("导出已取消")

def verify_source(source,reader,expected):
    if expected is not None and source_signature(source,reader)!=expected:
        raise ValueError("原始切片身份已变化，停止导出；请重新打开并核对归档")

def output_plane(reader,roi,channel,x,y,w,h):
    """Exact axis-aligned read or explicit nearest-neighbour rotated sampling."""
    if roi.angle==0:
        r=native_region(roi,reader.info)
        return reader.read_region(Region(0,r.x+x,r.y+y,w,h),[channel])[0]
    c,s=direction(roi.angle)
    xx=np.arange(x,x+w,dtype=np.float64)+.5-roi.width/2
    yy=np.arange(y,y+h,dtype=np.float64)[:,None]+.5-roi.height/2
    ix=np.floor(roi.cx+xx*c-yy*s).astype(np.int64)
    iy=np.floor(roi.cy+xx*s+yy*c).astype(np.int64)
    x0,y0=int(ix.min()),int(iy.min())
    x1,y1=int(ix.max())+1,int(iy.max())+1
    a=reader.read_region(Region(0,x0,y0,x1-x0,y1-y0),[channel])[0]
    return a[iy-y0,ix-x0]

def native_tiles(reader,roi,channel,cancel):
    dtype=np.dtype(reader.info.dtype)
    for y in range(0,roi.height,TILE):
        for x in range(0,roi.width,TILE):
            check_cancel(cancel)
            w,h=min(TILE,roi.width-x),min(TILE,roi.height-y)
            a=output_plane(reader,roi,channel,x,y,w,h)
            tile=np.zeros((TILE,TILE),dtype=dtype)
            tile[:h,:w]=a
            yield tile

def write_native(path,reader,roi,channel,bigtiff=False,cancel=None):
    native_region(roi,reader.info)
    if getattr(reader,"pixel_semantics","").startswith("decoded-rgba"):
        raise ValueError("OpenSlide RGBA不是原始显微镜像素")
    dtype=np.dtype(reader.info.dtype)
    # Conservative estimate including padded edge tiles and TIFF overhead.
    estimated=math.ceil(roi.width/TILE)*math.ceil(roi.height/TILE)*(TILE*TILE*dtype.itemsize+32)
    resolution=axis_um(reader.info,0)
    kwargs={} if resolution is None else {"resolution":(10000/resolution[0],10000/resolution[1]),"resolutionunit":"CENTIMETER"}
    tifffile.imwrite(path,data=native_tiles(reader,roi,channel,cancel),
                     shape=(roi.height,roi.width),dtype=dtype,tile=(TILE,TILE),
                     photometric="minisblack",metadata=None,
                     bigtiff=bool(bigtiff or estimated>=3_900_000_000),**kwargs)

def render_display(reader,roi,indices,styles,cancel=None,brightfield=None,rgb=False):
    if roi.width*roi.height>DISPLAY_MAX_PIXELS:
        raise ValueError("显示图超过16百万像素；请缩小ROI或仅导出原始TIFF")
    out=np.empty((roi.height,roi.width,3),np.uint8)
    for y in range(0,roi.height,TILE):
        for x in range(0,roi.width,TILE):
            check_cancel(cancel)
            w,h=min(TILE,roi.width-x),min(TILE,roi.height-y)
            planes=(output_plane(reader,roi,i,x,y,w,h) for i in indices)
            a=compose(planes,styles,h,w)
            if rgb and brightfield is not None:
                a=adjust_rgb(a,brightfield)
            out[y:y+h,x:x+w]=a
    return out

@dataclass(frozen=True)
class ScaleStyle:
    position: str="bottom-right"
    color: str="white"
    thickness: int=3
    font_size: int=14
    length_um: float|None=None
    background: bool=True

    def __post_init__(self):
        if self.position not in ("bottom-right","bottom-left","top-right","top-left") or self.color not in ("white","black"):
            raise ValueError("无效标尺位置或颜色")
        if not 1<=self.thickness<=12 or not 8<=self.font_size<=48:
            raise ValueError("无效标尺线宽或字号")
        if self.length_um is not None and (not math.isfinite(self.length_um) or self.length_um<=0):
            raise ValueError("标尺长度必须为有限正数")

def safe_name(value):
    import re
    value=re.sub(r'[^\w.-]+','_',str(value),flags=re.UNICODE).strip(" ._-")[:24]
    return value or "NA"

def roi_name(source,roi,index,mode="default"):
    if mode=="default":return f"ROI_{index:03d}_{roi.uid}"
    if mode not in ("group-sample-label","sample-label"):raise ValueError("未知命名模板")
    values=[safe_name(Path(source).stem),safe_name(roi.label)]
    if mode=="group-sample-label":values.insert(0,safe_name(roi.group))
    # UID suffix prevents collisions without interpreting animal IDs from filenames.
    return "_".join(values+[f"ROI{index:03d}",roi.uid[:12]])

def annotate(a,roi,info,label,scale,scale_style=None):
    from PIL import Image,ImageDraw,ImageFont
    im=Image.fromarray(a)
    draw=ImageDraw.Draw(im)
    font=ImageFont.load_default()
    w,h=im.size
    # Only draw a bar if it fits without misleading clipping.
    size=axis_um(info,roi.angle)
    record=None
    if scale_style is None and scale and size is not None and min(w,h)>=80:
        max_um=w*.25*size[0]
        power=10**math.floor(math.log10(max_um))
        length=max(k*power for k in (1,2,5) if k*power<=max_um)
        px=length/size[0]
        x=w-12-px
        y=h-16
        text=f"{length:g} um" if length<1000 else f"{length/1000:g} mm"
        box=draw.textbbox((0,0),text,font=font)
        tw=box[2]-box[0]
        draw.rectangle((max(0,min(x-4,w-16-tw)),max(0,y-19),w-5,h-6),fill="black")
        draw.line((x,y,x+px,y),fill="white",width=max(1,min(4,round(h/300))))
        draw.text((w-12-tw,y-16),text,font=font,fill="white")
        record={"length_um":length,"ideal_pixels":px}
    if scale_style is not None and scale:
        # Rebuild from unannotated pixels, so no default bar remains.
        im=Image.fromarray(a.copy())
        draw=ImageDraw.Draw(im)
        record=None
        if size is not None and min(w,h)>=80:
            style=scale_style
            max_um=w*.25*size[0]
            power=10**math.floor(math.log10(max_um))
            length=style.length_um or max(k*power for k in (1,2,5) if k*power<=max_um)
            px=length/size[0]
            try:font=ImageFont.load_default(size=style.font_size)
            except TypeError:font=ImageFont.load_default()
            text=f"{length:g} um" if length<1000 else f"{length/1000:g} mm"
            box=draw.textbbox((0,0),text,font=font);tw=box[2]-box[0];th=box[3]-box[1]
            margin=12;block=max(px,tw)
            if px<1 or block+2*margin>w or th+style.thickness+2*margin+5>h:
                raise ValueError("指定标尺长度或字体无法在此ROI内准确显示")
            left=margin if style.position.endswith("left") else w-margin-block
            top=margin if style.position.startswith("top") else h-margin-th-style.thickness-5
            if label and style.position=="top-left":top+=th+12
            if top+th+style.thickness+5>h-margin:raise ValueError("标尺与标注空间不足")
            y=top+th+4
            x=left+(block-px)/2
            if style.background:
                draw.rectangle((left-4,top-4,left+block+4,y+style.thickness+4),fill="black" if style.color=="white" else "white")
            draw.text((left+(block-tw)/2,top-box[1]),text,font=font,fill=style.color)
            draw.line((x,y,x+px,y),fill=style.color,width=style.thickness)
            record={"length_um":length,"ideal_pixels":px,"style":asdict(style)}
    if label and min(w,h)>=40:
        # ASCII channel index labels are robust on clean installations.
        text=label
        box=draw.textbbox((0,0),text,font=font)
        if box[2]+12<=w:
            draw.rectangle((2,2,box[2]+10,box[3]+8),fill="black")
            draw.text((5,4),text,font=font,fill="white")
    return im,record

def display_specs(info,styles=None,channels=(0,),aliases=None):
    """Single source of truth for preview and exported display image choices."""
    from dataclasses import replace
    aliases=channel_aliases(info,aliases)
    defaults=default_styles(info.channels,info.dtype)
    selected=tuple(styles) if styles is not None else defaults
    if len(selected)!=len(info.channels):raise ValueError("style channel count mismatch")
    specs=[(f"C{i+1:02d}",(i,),(replace(s,enabled=True),),aliases[i],False) for i,s in enumerate(selected)]
    if styles is not None:
        indices=tuple(i for i,s in enumerate(styles) if s.enabled)
        specs.append(("Merge",indices,tuple(styles[i] for i in indices),"Merge",False))
    elif tuple(channels)==(0,1,2):
        ss=tuple(replace(defaults[i],color=tuple(255 if k==i else 0 for k in range(3))) for i in range(3))
        specs.append(("RGB",(0,1,2),ss,"RGB",True))
    else:
        i=channels[0]
        specs.append(("Gray",(i,),(replace(defaults[i],color=(255,255,255)),),"Gray",False))
    return specs

def preview_display(reader,roi,name,*,styles=None,channels=(0,),aliases=None,
                    brightfield=None,scale=True,labels=True,cancel=None,scale_style=None):
    if roi.legacy_source or not fits(roi,reader.info):raise ValueError("无效ROI")
    spec=next((s for s in display_specs(reader.info,styles,channels,aliases) if s[0]==name),None)
    if spec is None:raise ValueError("无效预览通道")
    _,indices,ss,label,rgb=spec
    a=render_display(reader,roi,indices,ss,cancel,brightfield,rgb)
    return annotate(a,roi,reader.info,label if labels else "",scale,scale_style)

def export_bundle(reader,roi,destination,*,source="",native=True,display=True,fmt="png",
                  scale=True,labels=True,bigtiff=False,styles=None,brightfield=None,
                  channels=(0,),cancel=None,aliases=None,expected_source=None,scale_style=None,naming="default",roi_index=1):
    from PIL import Image
    dst=Path(destination)
    if dst.exists():
        raise FileExistsError(str(dst))
    if roi.legacy_source:
        raise ValueError('历史保护区不能作为新ROI导出')
    verify_source(source,reader,expected_source)
    aliases=channel_aliases(reader.info,aliases)
    prefix="" if naming=="default" else roi_name(source,roi,roi_index,naming)+"_"
    if not fits(roi,reader.info) or not (native or display) or fmt not in ("png","jpeg","tiff"):
        raise ValueError("invalid export request")
    if native:
        native_region(roi,reader.info)
        if getattr(reader,"pixel_semantics","").startswith("decoded-rgba"):
            raise ValueError("decoded RGB/RGBA不能标记为原始显微镜通道")
    if display and roi.width*roi.height>DISPLAY_MAX_PIXELS:
        raise ValueError("显示图超过16百万像素；请选择较小ROI或仅导出原始TIFF")
    temp=Path(tempfile.mkdtemp(prefix=".bioslide-",dir=dst.parent))
    files=[]
    try:
        info=reader.info
        defaults=default_styles(info.channels,info.dtype)
        selected=tuple(styles) if styles is not None else defaults
        if len(selected)!=len(info.channels):
            raise ValueError("style channel count mismatch")
        from dataclasses import replace
        if native:
            for i,name in enumerate(info.channels):
                check_cancel(cancel)
                filename=f"{prefix}raw_C{i+1:02d}"+("_"+safe_name(aliases[i]) if prefix else "")+".tif"
                write_native(temp/filename,reader,roi,i,bigtiff,cancel)
                files.append({"file":filename,"kind":"native_exact","channel":i,"name":name,"alias":aliases[i]})
        def save_display(name,indices,ss,label,rgb=False):
            check_cancel(cancel)
            a=render_display(reader,roi,indices,ss,cancel,brightfield,rgb)
            im,bar=annotate(a,roi,info,label if labels else "",scale,scale_style)
            ext={"png":"png","jpeg":"jpg","tiff":"tif"}[fmt]
            fn=f"{prefix}display_{name}"+("_"+safe_name(label) if prefix and name.startswith("C") else "")+f".{ext}"
            opts={"quality":95,"subsampling":0} if fmt=="jpeg" else {}
            im.save(temp/fn,format=fmt.upper(),**opts)
            with (temp/fn).open("rb") as stream:
                digest=hashlib.file_digest(stream,"sha256").hexdigest()
            files.append({"file":fn,"kind":"display_rgb8","channels":list(indices),"scale_bar":bar,"requested_label":label if labels else "","sha256":digest})
        if display:
            for name,indices,ss,label,rgb in display_specs(info,styles,channels,aliases):
                save_display(name,indices,ss,label,rgb)
        check_cancel(cancel)
        manifest={"version":1,"source":str(source),"source_format":info.source_format,
                  "pixel_semantics":getattr(reader,"pixel_semantics","native-reader"),
                  "series":getattr(reader,"series",None),"z":getattr(reader,"z",None),"t":getattr(reader,"t",None),
                  "level":0,"roi":asdict(roi),"source_corners":roi.corners(),
                  "source_dtype":np.dtype(info.dtype).name,"channels":list(info.channels),"channel_aliases":list(aliases),
                  "pixel_size_xy_um":[info.pixel_size_x_um,info.pixel_size_y_um],
                  "output_axis_um":axis_um(info,roi.angle),
                  "resampling":"none" if roi.angle==0 else "nearest_neighbor_pixel_centers",
                  "fluorescence_styles":[asdict(s) for s in styles] if styles is not None else None,
                  "brightfield_style":asdict(brightfield) if brightfield is not None else None,
                  "naming":naming,"scale_style":asdict(scale_style) if scale_style else None,"files":files}
        if expected_source is not None:manifest["source_signature"]=expected_source
        (temp/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        check_cancel(cancel)
        verify_source(source,reader,expected_source)
        if dst.exists():
            raise FileExistsError(str(dst))
        temp.rename(dst)
        return manifest
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def channel_aliases(info,aliases=None):
    """Export-only ASCII labels; original metadata and channel order are immutable."""
    if aliases is None:
        return tuple(f"C{i+1}" for i in range(len(info.channels)))
    if not isinstance(aliases,(list,tuple)) or len(aliases)!=len(info.channels):
        raise ValueError("通道标注数量不匹配")
    import re
    values=tuple(aliases)
    if any(not isinstance(s,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _./()+-]{0,39}",s) for s in values):
        raise ValueError("通道标注须为1–40个英文字母、数字或常用符号")
    if len(set(s.casefold() for s in values))!=len(values):
        raise ValueError("通道标注不得重复")
    return values

def export_batch(reader,rois,destination,*,progress=None,cancel=None,**options):
    """All-or-nothing directory publication; one reader, one ROI at a time."""
    rois=tuple(rois)
    dst=Path(destination)
    if dst.exists():
        raise FileExistsError(str(dst))
    if not 1<=len(rois)<=500 or len({r.uid for r in rois})!=len(rois):
        raise ValueError("无效ROI批次")
    native=options.get("native",True)
    display=options.get("display",True)
    if not (native or display):
        raise ValueError("请至少选择一种导出类型")
    verify_source(options.get("source",""),reader,options.get("expected_source"))
    channel_aliases(reader.info,options.get("aliases"))
    for roi in rois:
        if roi.legacy_source or not fits(roi,reader.info):
            raise ValueError("批次包含历史保护区或越界ROI")
        if native:
            native_region(roi,reader.info)
            if getattr(reader,"pixel_semantics","").startswith("decoded-rgba"):
                raise ValueError("解码RGB不能标记为原始显微镜通道")
        if display and roi.width*roi.height>DISPLAY_MAX_PIXELS:
            raise ValueError("批次包含超过1600万像素的显示ROI")
    check_cancel(cancel)
    temp=Path(tempfile.mkdtemp(prefix=".bioslide-batch-",dir=dst.parent))
    records=[]
    try:
        for i,roi in enumerate(rois,1):
            check_cancel(cancel)
            folder=roi_name(options.get("source",""),roi,i,options.get("naming","default"))
            manifest=export_bundle(reader,roi,temp/folder,cancel=cancel,roi_index=i,**options)
            records.append({"uid":roi.uid,"group":roi.group,"label":roi.label,
                            "folder":folder,"manifest":folder+"/manifest.json",
                            "file_count":len(manifest["files"])})
            if progress is not None:
                progress(i,len(rois))
        check_cancel(cancel)
        summary={"version":1,"source":str(options.get("source","")),
                 "channel_aliases":list(channel_aliases(reader.info,options.get("aliases"))),
                 "roi_count":len(records),"records":records}
        (temp/"batch_manifest.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        if dst.exists():
            raise FileExistsError(str(dst))
        check_cancel(cancel)
        verify_source(options.get("source",""),reader,options.get("expected_source"))
        temp.rename(dst)
        return summary
    finally:
        if temp.exists():
            shutil.rmtree(temp)
