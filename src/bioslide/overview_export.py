"""Calibrated overview/detail figure export, separate from raw quantitation."""
from pathlib import Path
from dataclasses import asdict,replace
import base64,hashlib,json,math,tempfile,shutil
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from .reader import Region
from .roi import fits,axis_um
from .roi_export import TILE,output_plane,check_cancel
from .roi_archive import source_signature
from .fluorescence import default_styles,compose
from .display_recipe import adjust_rgb
from .image_layout_bridge import REFERENCE,MAX_TOTAL_BYTES,_matrix_key

MAX_LEVEL_PIXELS=16_000_000
MAX_DETAILS=8

def plan_overview(info,max_side):
    if type(max_side) is not int or not 256<=max_side<=3200:
        raise ValueError("全景最长边须为256–3200像素")
    candidates=[(i,lv) for i,lv in enumerate(info.levels) if lv.width*lv.height<=MAX_LEVEL_PIXELS]
    if not candidates:raise ValueError("没有安全大小的金字塔层；暂不对巨大单层切片执行全图解码")
    base=info.levels[0]
    # Choose a level sufficiently resolved for desired size, or best bounded fallback.
    target=min(1.,max_side/max(base.width,base.height))
    good=[(i,lv) for i,lv in candidates if min(lv.width/base.width,lv.height/base.height)>=target]
    i,lv=min(good,key=lambda x:x[1].width*x[1].height) if good else max(candidates,key=lambda x:x[1].width*x[1].height)
    ratio=min(1.,max_side/max(lv.width,lv.height))
    w,h=max(1,round(lv.width*ratio)),max(1,round(lv.height*ratio))
    # Backend supplies level-space downsample. Do not substitute base/rounded-level size.
    sx,sy=lv.downsample_x*lv.width/w,lv.downsample_y*lv.height/h
    return i,w,h,sx,sy

def display_config(reader,channels,styles,brightfield):
    info=reader.info;defaults=default_styles(info.channels,info.dtype)
    if styles is not None:
        if len(styles)!=len(defaults):raise ValueError("通道配置不一致")
        ids=tuple(i for i,s in enumerate(styles) if s.enabled)
        if not ids:raise ValueError("请至少开启一个荧光通道")
        return ids,tuple(styles[i] for i in ids),False,None
    ids=tuple(channels)
    if ids==(0,1,2) and tuple(n.lower() for n in info.channels[:3])==("red","green","blue"):
        ss=tuple(replace(defaults[i],color=tuple(255 if k==i else 0 for k in range(3))) for i in ids)
        alpha=3 if tuple(n.lower() for n in info.channels[:4])==("red","green","blue","alpha") else None
        return ids,ss,True,alpha
    if len(ids)==1 and 0<=ids[0]<len(defaults):
        return ids,(replace(defaults[ids[0]],color=(255,255,255)),),False,None
    raise ValueError("请选择单通道、荧光Merge或RGB显示")

def render(reader,*,level=None,roi=None,channels=(0,),styles=None,brightfield=None,cancel=None):
    ids,ss,rgb,alpha=display_config(reader,channels,styles,brightfield)
    if roi is None:
        lv=reader.info.levels[level];w,h=lv.width,lv.height
    else:w,h=roi.width,roi.height
    if w*h>MAX_LEVEL_PIXELS:raise ValueError("图像超过1600万像素预算")
    out=np.empty((h,w,3),np.uint8)
    for y in range(0,h,TILE):
        for x in range(0,w,TILE):
            check_cancel(cancel)
            ww,hh=min(TILE,w-x),min(TILE,h-y)
            def read(i):
                if roi is not None:return output_plane(reader,roi,i,x,y,ww,hh)
                return reader.read_region(Region(level,x,y,ww,hh),[i])[0]
            a=compose((read(i) for i in ids),ss,hh,ww)
            if rgb and brightfield is not None:a=adjust_rgb(a,brightfield)
            if alpha is not None:
                if np.dtype(reader.info.dtype)!=np.dtype("uint8"):raise ValueError("不支持非8位Alpha")
                t=read(alpha).astype(np.float32)[...,None]/255
                a=np.rint(a*t+255*(1-t)).astype(np.uint8)
            out[y:y+hh,x:x+ww]=a
    return Image.fromarray(out)

def scale_spec(width,um_per_pixel,length_um=None):
    if um_per_pixel is None:
        if length_um is not None:raise ValueError("无物理校准，不能指定比例尺")
        return None
    if not math.isfinite(um_per_pixel) or um_per_pixel<=0:raise ValueError("无效比例尺校准")
    if width<40:
        if length_um is not None:raise ValueError("图片太窄，不能绘制指定比例尺")
        return None
    max_px=min(width*.35,width-12)
    if length_um is None:
        mx=max_px*um_per_pixel
        p=10**math.floor(math.log10(mx))
        length_um=max(k*p for k in (1,2,5) if k*p<=mx)
    if not math.isfinite(length_um) or length_um<=0:raise ValueError("比例尺长度必须大于0")
    ideal=length_um/um_per_pixel
    if ideal>max_px or ideal<10:
        raise ValueError("比例尺长度不适合输出尺寸（需10像素至图宽35%）")
    pixels=round(ideal)
    return {"length_um":length_um,"ideal_pixels":ideal,"drawn_pixels":pixels,
            "um_per_output_pixel":um_per_pixel,"relative_rounding_error":abs(pixels-ideal)/ideal}

def with_scale(im,scale):
    if scale is None:return im.copy(),0
    w,h=im.size
    try:font=ImageFont.load_default(size=max(10,min(32,round(w/65))))
    except TypeError:font=ImageFont.load_default()
    val=scale["length_um"]
    label=f"{val/1000:g} mm" if val>=1000 else f"{val:g} um"
    box=font.getbbox(label);tw=box[2]-box[0];th=box[3]-box[1]
    if tw+8>w:raise ValueError("比例尺文字无法完整显示")
    footer=th+16
    out=Image.new("RGB",(w,h+footer),"white");out.paste(im,(0,0))
    d=ImageDraw.Draw(out);px=scale["drawn_pixels"]
    x=w-max(px,tw)-5;y=h+4
    d.rectangle((x,y,x+px-1,y+max(1,min(4,w//300))),fill="black")
    d.text((x,h+9-box[1]),label,font=font,fill="black")
    return out,footer

def project_file(root,items,row):
    sources=[];cols=[];cells={};total=0
    for i,item in enumerate(items,1):
        p=root/item["file"];raw=p.read_bytes();total+=len(raw)
        if total>MAX_TOTAL_BYTES:raise ValueError("组图超过128 MiB")
        aid="matrix-bioslide-overview-"+str(i)+"-"+item["sha256"][:16]
        item["asset_id"]=aid;col=item["column"];cols.append(col)
        cells[_matrix_key(row,col)]=aid
        sources.append({"id":aid,"name":p.name,"mime":"image/png","data":"data:image/png;base64,"+base64.b64encode(raw).decode("ascii"),"sha256":item["sha256"],"recipe":None})
    project={"format":"assay-matrix","version":1,"template":"custom","rows":[row],"cols":cols,"cells":cells,"cellOpts":{},
             "settings":{"width":240,"gap":2,"ratio":1,"font":8,"fit":"contain","letter":"A","scaleOn":False,"panelAuto":False,"hideRowLabels":False,"hideColLabels":False,"targetDpi":300,"plotFont":"","plotPt":None,"insetLines":False,"pixel":0,"bar":0},"sources":sources}
    p=root/"assay-matrix.json"
    p.write_text(json.dumps(project,ensure_ascii=False,separators=(",",":"),allow_nan=False),encoding="utf-8")
    return hashlib.sha256(p.read_bytes()).hexdigest()

def export_overview(reader,rois,destination,*,source,expected_source=None,channels=(0,),styles=None,
                    brightfield=None,max_side=2000,overview_bar=None,detail_bar=None,scale=True,cancel=None):
    rois=tuple(rois);dst=Path(destination)
    if dst.exists():raise FileExistsError(str(dst))
    if not 1<=len(rois)<=MAX_DETAILS or len({r.uid for r in rois})!=len(rois) or any(r.legacy_source or not fits(r,reader.info) for r in rois):
        raise ValueError("请选择1–8个有效新ROI")
    sig=source_signature(source,reader)
    if expected_source is not None and sig!=expected_source:raise ValueError("切片身份已变化")
    info=reader.info
    level,w,h,sx,sy=plan_overview(info,max_side)
    # Reject insufficient spatial coverage instead of silently misaligning boxes.
    lv=info.levels[level];base=info.levels[0]
    if abs(lv.width*lv.downsample_x-base.width)>max(2,lv.downsample_x) or abs(lv.height*lv.downsample_y-base.height)>max(2,lv.downsample_y):
        raise ValueError("金字塔物理覆盖与原图尺寸不一致，不能可靠定位")
    ux=None if info.pixel_size_x_um is None or info.pixel_size_y_um is None else info.pixel_size_x_um*sx
    ov_bar=scale_spec(w,ux,overview_bar) if scale else None
    bars=[]
    for r in rois:
        if r.width*r.height>MAX_LEVEL_PIXELS:raise ValueError("局部ROI过大")
        a=axis_um(info,r.angle)
        bars.append(scale_spec(r.width,None if a is None else a[0],detail_bar) if scale else None)
    check_cancel(cancel)
    temp=Path(tempfile.mkdtemp(prefix=".bioslide-overview-",dir=dst.parent))
    try:
        im=render(reader,level=level,channels=channels,styles=styles,brightfield=brightfield,cancel=cancel)
        if im.size!=(w,h):im=im.resize((w,h),Image.Resampling.LANCZOS)
        items=[]
        def save(image,name,column,bar,extra):
            rendered,footer=with_scale(image,bar)
            p=temp/name;rendered.save(p,format="PNG")
            return {"file":name,"column":column,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),
                    "content_size":list(image.size),"output_size":list(rendered.size),"footer_px":footer,
                    "scale_bar":bar,"scale_status":"drawn" if bar else ("disabled" if not scale else "unavailable"),**extra}
        clean=save(im,"overview_clean.png","Overview",ov_bar,{"kind":"overview_clean"})
        marked=im.copy();draw=ImageDraw.Draw(marked)
        boxes=[]
        for i,r in enumerate(rois,1):
            pts=[(x/sx,y/sy) for x,y in r.corners()]
            draw.line(pts+[pts[0]],fill="#000000",width=5)
            draw.line(pts+[pts[0]],fill="#ffda42",width=2)
            x,y=pts[0];x=min(max(2,x),max(2,w-30));y=min(max(2,y-12),max(2,h-15))
            draw.rectangle((x,y,x+24,y+13),fill="black");draw.text((x+2,y+1),str(i),fill="#ffda42")
            boxes.append({"number":i,"roi_uid":r.uid,"source_corners":r.corners(),"overview_corners":pts})
        items.append(save(marked,"overview_marked.png","Overview",ov_bar,{"kind":"overview_marked","boxes":boxes}))
        for i,(r,bar) in enumerate(zip(rois,bars),1):
            check_cancel(cancel)
            local=render(reader,roi=r,channels=channels,styles=styles,brightfield=brightfield,cancel=cancel)
            items.append(save(local,f"detail_{i:02d}.png",f"Detail {i}",bar,{"kind":"detail","roi":asdict(r),"source_corners":r.corners(),"axis_um":axis_um(info,r.angle),"resampling":"none" if r.angle==0 else "nearest-neighbor"}))
        if source_signature(source,reader)!=sig:raise ValueError("导出期间切片身份变化")
        group=rois[0].group if all(r.group==rois[0].group for r in rois) else ""
        row=(group or Path(source).stem).replace("\n"," ").replace("\r"," ")[:120] or "Slide"
        project_sha=project_file(temp,items,row)
        meta={"format":"bioslide-overview-detail","version":1,"source":sig,"image_layout_revision":REFERENCE,
              "level":level,"level_downsample_xy":[lv.downsample_x,lv.downsample_y],"overview_source_pixels_per_output_xy":[sx,sy],
              "overview_resize":"Lanczos" if (w,h)!=(lv.width,lv.height) else "none",
              "orientation":"level-zero, no view rotation or flip","channels":list(channels),
              "fluorescence_styles":[asdict(s) for s in styles] if styles is not None else None,
              "brightfield_style":asdict(brightfield) if brightfield is not None else None,
              "display_only":True,"alpha_background":"white for named RGB8 alpha",
              "project_sha256":project_sha,"clean_overview":clean,"items":items}
        (temp/"bioslide-sources.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        (temp/"README.txt").write_text("在image-layout实验矩阵打开assay-matrix.json。\n全景带框及局部各自比例尺在独立底边，不覆盖组织；无校准时不绘制。\n无框全景另存。定位框以原图坐标映射；图像与标注为展示衍生物。保留来源清单。\n",encoding="utf-8")
        check_cancel(cancel)
        if dst.exists():raise FileExistsError(str(dst))
        temp.rename(dst)
        return meta
    finally:
        if temp.exists():shutil.rmtree(temp)
