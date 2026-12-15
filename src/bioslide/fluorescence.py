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
