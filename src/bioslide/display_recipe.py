"""Versioned display-only recipes, exact channel/order/dtype compatibility."""
from dataclasses import dataclass,asdict
import math
import numpy as np
from .fluorescence import ChannelStyle

@dataclass(frozen=True)
class BrightfieldStyle:
    brightness: float=0.
    contrast: float=1.
    saturation: float=1.
    hue: float=0.
    temperature: float=0.
    tint: float=0.
    gamma: float=1.
    def __post_init__(self):
        bounds=((-1,1),(0,3),(0,3),(-180,180),(-1,1),(-1,1),(.1,5))
        for v,(lo,hi) in zip(asdict(self).values(),bounds):
            if type(v) not in (float,int) or not math.isfinite(v) or not lo<=v<=hi:
                raise ValueError("invalid brightfield parameter")

def adjust_rgb(rgb,style):
    """Display RGB8 only. Hue rotation in luma/chroma plane; not stain separation."""
    if rgb.dtype!=np.uint8 or rgb.ndim!=3 or rgb.shape[2]!=3:
        raise ValueError("expected RGB8")
    if style==BrightfieldStyle():
        return rgb.copy()
    a=rgb.astype(np.float64)/255
    a=(a-.5)*style.contrast+.5+style.brightness
    a=a*np.array([1+.25*style.temperature,1+.25*style.tint,1-.25*style.temperature])
    y=a@np.array([.299,.587,.114])
    u=a[:,:,2]-y
    v=a[:,:,0]-y
    rad=math.radians(style.hue)
    c,s=math.cos(rad),math.sin(rad)
    uu=(c*u-s*v)*style.saturation
    vv=(s*u+c*v)*style.saturation
    a=np.stack((y+vv,y-(.299*vv+.114*uu)/.587,y+uu),axis=-1)
    a=np.power(np.clip(a,0,1),1/style.gamma)
    return np.rint(a*255).astype(np.uint8)

def make_recipe(info,kind,style):
    if kind=="fluorescence":
        if len(style)!=len(info.channels):
            raise ValueError("channel count mismatch")
        values=[asdict(s) for s in style]
        for value in values:
            value["color"]=list(value["color"])
    elif kind=="brightfield":
        values=asdict(style)
    else:
        raise ValueError("unknown recipe")
    return {"version":1,"kind":kind,"channels":list(info.channels),"dtype":np.dtype(info.dtype).name,"parameters":values}

def parse_recipe(record,info):
    if not isinstance(record,dict) or set(record)!={"version","kind","channels","dtype","parameters"} or record["version"]!=1:
        raise ValueError("unsupported recipe schema")
    if record["channels"]!=list(info.channels) or record["dtype"]!=np.dtype(info.dtype).name:
        raise ValueError("通道名称、顺序或位深不匹配")
    kind=record["kind"]
    p=record["parameters"]
    if kind=="fluorescence":
        if not isinstance(p,list) or len(p)!=len(info.channels):
            raise ValueError("invalid fluorescence recipe")
        return kind,tuple(ChannelStyle(**{**s,"color":tuple(s["color"])}) for s in p)
    if kind=="brightfield":
        if tuple(x.lower() for x in info.channels[:3])!=("red","green","blue"):
            raise ValueError("not RGB")
        return kind,BrightfieldStyle(**p)
    raise ValueError("unknown recipe type")
