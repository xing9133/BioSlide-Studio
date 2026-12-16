"""Immutable display recipes and additive fluorescence compositing, not quantitation."""
from dataclasses import dataclass
import math
import numpy as np

@dataclass(frozen=True)
class ChannelStyle:
    enabled: bool
    color: tuple[int,int,int]
    low: float
    high: float
    gamma: float=1.0

    def __post_init__(self):
        if type(self.enabled) is not bool or not isinstance(self.color,tuple) or len(self.color)!=3 or any(type(c) is not int or not 0<=c<=255 for c in self.color):
            raise ValueError("invalid channel color/visibility")
        if not all(math.isfinite(x) for x in (self.low,self.high,self.gamma)) or self.high<=self.low or self.gamma<=0:
            raise ValueError("invalid display window or gamma")

_PALETTE=((74,112,255),(0,255,72),(255,50,65),(255,0,255),(0,255,255),(255,220,0))

def default_color(name,index):
    n=name.casefold().replace(" ","").replace("-","")
    if any(x in n for x in ("dapi","hoechst")):
        return (74,112,255)
    if any(x in n for x in ("fitc","gfp","alexa488","af488")):
        return (0,255,72)
    if any(x in n for x in ("cy3","tritc","alexa555","af555","alexa568","af568","mcherry")):
        return (255,50,65)
    if any(x in n for x in ("cy5","alexa647","af647")):
        return (255,0,255)
    return _PALETTE[index%len(_PALETTE)]

def default_styles(names,dtype):
    dt=np.dtype(dtype)
    lim=np.iinfo(dt) if dt.kind in "ui" else None
    low,high=(float(lim.min),float(lim.max)) if lim is not None else (0.,1.)
    return tuple(ChannelStyle(True,default_color(name,i),low,high) for i,name in enumerate(names))

def compose(planes,styles,height,width):
    """Input planes correspond only to enabled styles, in channel order.
    Additive saturated RGB display; gamma convention 1/gamma. Original unchanged.
    """
    styles=tuple(styles)
    if any(not s.enabled for s in styles):
        raise ValueError("compose expects enabled styles only")
    rgb=np.zeros((height,width,3),dtype=np.float32)
    for plane,s in zip(planes,styles,strict=True):
        plane=np.asarray(plane)
        if plane.shape!=(height,width):
            raise ValueError("plane shape mismatch")
        v=(plane.astype(np.float64)-s.low)/(s.high-s.low)
        v=np.clip(np.nan_to_num(v,nan=0.,posinf=1.,neginf=0.),0,1)
        if s.gamma!=1.:
            v=np.power(v,1/s.gamma)
        for i,c in enumerate(s.color):
            if c:
                rgb[:,:,i]+=v*c
        np.minimum(rgb,255,out=rgb)
    return np.rint(rgb).astype(np.uint8)


def sample_histogram(reader,channel):
    """Deterministic 3x3 grid on coarsest level, <=147456 samples.
    Approximate display range, never a quantitative full-slide histogram.
    """
    from .reader import Region
    level=len(reader.info.levels)-1
    lv=reader.info.levels[level]
    w,h=min(128,lv.width),min(128,lv.height)
    xs=sorted(set(round((lv.width-w)*i/2) for i in range(3)))
    ys=sorted(set(round((lv.height-h)*i/2) for i in range(3)))
    parts=[]
    for y in ys:
        for x in xs:
            a=reader.read_region(Region(level,x,y,w,h),[channel])[0].ravel()
            parts.append(a[np.isfinite(a)])
    values=np.concatenate(parts).astype(np.float64)
    if not values.size:
        raise ValueError("没有有限强度像素")
    low,high=np.percentile(values,[1,99])
    positive=values[values>0]
    display_low,display_high=np.percentile(positive,[1,99.5]) if positive.size else (low,high)
    counts,edges=np.histogram(values,bins=64)
    return {"level":level,"n":int(values.size),"low":float(low),"high":float(high),
            "display_low":float(display_low),"display_high":float(display_high),
            "counts":counts.tolist(),"edges":edges.tolist()}


def auto_display_styles(reader):
    """Bounded display sampling. Keep uint background above zero visible."""
    from dataclasses import replace
    result=[]
    for i,style in enumerate(default_styles(reader.info.channels,reader.info.dtype)):
        data=sample_histogram(reader,i)
        high=data['display_high']
        low=data['display_low']-.15*(high-data['display_low'])
        if np.dtype(reader.info.dtype).kind=='u':low=max(0.,low)
        result.append(replace(style,low=low,high=high,gamma=1.3) if high>low else style)
    return tuple(result)
