"""Bounded CPU template search for historical crops; suggestions, not identity proof."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import math
import numpy as np
from PIL import Image
from .reader import Region
from .roi import ROI

MAX_SEARCH=16_000_000
MAX_QUERY=16_000_000
BLOCK=512
MAX_TEMPLATE=384
MIN_TEMPLATE=24

@dataclass(frozen=True)
class Match:
    roi: ROI
    score: float
    level: int
    box: tuple

def load_query(path,plane="luma",rotation=0):
    with Image.open(path) as im:
        if im.width*im.height>MAX_QUERY:
            raise ValueError("旧裁剪图超过1600万像素，请使用未加标注的缩小副本")
        if getattr(im,"n_frames",1)!=1:
            raise ValueError("请选择单页历史裁剪图")
        if im.mode in ("I","F","L","I;16","I;16B","I;16L"):
            a=np.array(im,dtype=np.float32)
        else:
            if "A" in im.getbands() and im.getchannel("A").getextrema()!=(255,255):
                raise ValueError("透明背景图片不适合该匹配模式")
            rgb=np.array(im.convert("RGB"),dtype=np.float32)
            if plane=="luma":
                a=rgb@np.array([.299,.587,.114],dtype=np.float32)
            elif plane in ("red","green","blue"):
                a=rgb[:,: ,("red","green","blue").index(plane)]
            else:
                raise ValueError("未知查询通道")
    if rotation not in (0,90,180,270):
        raise ValueError("仅支持明确的90度倍数旋转")
    return np.ascontiguousarray(np.rot90(a,rotation//90))

def _sum_windows(a,h,w):
    s=np.pad(a,((1,0),(1,0))).cumsum(0,dtype=np.float64).cumsum(1,dtype=np.float64)
    return s[h:,w:]-s[:-h,w:]-s[h:,:-w]+s[:-h,:-w]

def ncc(patch,template):
    """Zero-mean normalized correlation; exact valid window output."""
    a=np.asarray(patch,dtype=np.float64)
    t=np.asarray(template,dtype=np.float64)
    h,w=t.shape
    if a.ndim!=2 or min(a.shape[0]-h,a.shape[1]-w)<0:
        raise ValueError("template larger than patch")
    if not np.isfinite(a).all() or not np.isfinite(t).all():
        raise ValueError("匹配暂不支持非有限像素")
    t=t-t.mean()
    tn=np.linalg.norm(t)
    if tn<=1e-8:
        raise ValueError("裁剪图缺少可识别纹理")
    a=a-a.mean()
    # Keep a bounded FFT working set via overlapping search tiles.
    shape=(a.shape[0]+h-1,a.shape[1]+w-1)
    numerator=np.fft.irfft2(np.fft.rfft2(a,s=shape,axes=(0,1))*np.fft.rfft2(t[::-1,::-1],s=shape,axes=(0,1)),s=shape,axes=(0,1))[h-1:a.shape[0],w-1:a.shape[1]]
    sums=_sum_windows(a,h,w)
    var=np.maximum(0,_sum_windows(a*a,h,w)-sums*sums/(h*w))
    denom=tn*np.sqrt(var)
    return np.clip(np.divide(numerator,denom,out=np.full_like(numerator,-1.),where=denom>1e-8),-1,1)

def _level(reader,width,height,bounds):
    info=reader.info
    x0,y0,x1,y1=bounds
    for i,lv in enumerate(info.levels):
        sx,sy=lv.downsample_x,lv.downsample_y
        w,h=round(width/sx),round(height/sy)
        left,top=max(0,math.floor(x0/sx)),max(0,math.floor(y0/sy))
        right,bottom=min(lv.width,math.ceil(x1/sx)),min(lv.height,math.ceil(y1/sy))
        if MIN_TEMPLATE<=min(w,h) and max(w,h)<=MAX_TEMPLATE and right-left>=w and bottom-top>=h and (right-left)*(bottom-top)<=MAX_SEARCH:
            return i,left,top,right,bottom,w,h
    raise ValueError("无符合预算且保留足够纹理的金字塔层级；请缩小搜索范围或核对原始ROI尺寸")

def find_candidates(reader,query,channel,width,height,*,bounds=None,limit=5,source="historical crop",cancel=None):
    """Search explicit native-pixel footprint, one channel, one usable level.
    Results are approximate bounding protection regions, never automatically saved.
    """
    lv0=reader.info.levels[0]
    if not 0<=channel<len(reader.info.channels) or not 1<=limit<=10:
        raise ValueError("无效通道或候选数量")
    if not all(math.isfinite(v) and v>0 for v in (width,height)):
        raise ValueError("无效原图尺寸")
    query=np.asarray(query,dtype=np.float32)
    if query.ndim!=2 or min(query.shape)<MIN_TEMPLATE or query.size>MAX_QUERY or not np.isfinite(query).all() or np.std(query,dtype=np.float64)<1e-8:
        raise ValueError("裁剪图尺寸不足或缺少有效纹理")
    bounds=(0,0,lv0.width,lv0.height) if bounds is None else tuple(bounds)
    if len(bounds)!=4 or not all(math.isfinite(v) for v in bounds):
        raise ValueError("无效搜索范围")
    level,left,top,right,bottom,w,h=_level(reader,width,height,bounds)
    lv=reader.info.levels[level]
    t=np.asarray(Image.fromarray(query).resize((w,h),Image.Resampling.BILINEAR),dtype=np.float64)
    if np.std(t)<1e-8:
        raise ValueError("缩小后裁剪图缺少可识别纹理")
    found=[]
    for y in range(top,bottom-h+1,BLOCK):
        for x in range(left,right-w+1,BLOCK):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("匹配已取消")
            ny=min(BLOCK,bottom-h+1-y)
            nx=min(BLOCK,right-w+1-x)
            patch=reader.read_region(Region(level,x,y,nx+w-1,ny+h-1),[channel])[0]
            scores=ncc(patch,t)
            for _ in range(limit):
                iy,ix=np.unravel_index(np.argmax(scores),scores.shape)
                score=float(scores[iy,ix])
                if score<=0:
                    break
                found.append((score,x+int(ix),y+int(iy)))
                scores[max(0,iy-h//2):min(ny,iy+h//2+1),max(0,ix-w//2):min(nx,ix+w//2+1)]=-1
    digest=hashlib.sha256(query.tobytes()).hexdigest()
    selected=[]
    for score,x,y in sorted(found,reverse=True):
        if any(abs(x-oldx)<w/2 and abs(y-oldy)<h/2 for _,oldx,oldy in selected):
            continue
        selected.append((score,x,y))
        if len(selected)>=limit:
            break
    results=[]
    for score,x,y in selected:
        sx,sy=lv.downsample_x,lv.downsample_y
        box=(x*sx,y*sy,(x+w)*sx,(y+h)*sy)
        # One coarse-pixel safety margin on each side for approximate registration.
        mx,my=(sx,sy) if level else (0,0)
        x0=max(0,math.floor(box[0]-mx))
        y0=max(0,math.floor(box[1]-my))
        x1=min(lv0.width,math.ceil(box[2]+mx))
        y1=min(lv0.height,math.ceil(box[3]+my))
        uid=hashlib.sha256(f"{digest}:{channel}:{level}:{x}:{y}:{w}:{h}".encode()).hexdigest()[:32]
        name=Path(source).name
        note=f"历史裁剪匹配候选；NCC={score:.5f}；level={level}；原图匹配框={box}；保护框可能含边缘余量"
        r=ROI((x0+x1)/2,(y0+y1)/2,x1-x0,y1-y0,label=name[:120],note=note[:500],uid=uid,
              legacy_source="crop-match:"+name[:400]+":"+digest,
              legacy_name=f"{name[:120]} | NCC {score:.4f}",legacy_kind="reviewed crop match",
              legacy_points=((box[0],box[1]),(box[2],box[1]),(box[2],box[3]),(box[0],box[3])))
        results.append(Match(r,score,level,box))
    return results
