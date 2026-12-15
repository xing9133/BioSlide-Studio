"""Immutable level-zero rectangles in pixel-edge coordinates.

Angle rotates source x-axis clockwise in image coordinates (y down).
Orientation modulo 180: geometry only, not an export pixel ordering.
"""
from dataclasses import dataclass, field
from uuid import uuid4
import math
from .reader import Region

def direction(angle):
    a=math.radians(angle)
    return math.cos(a),math.sin(a)

@dataclass(frozen=True)
class ROI:
    cx: float
    cy: float
    width: int
    height: int
    angle: float=0.
    group: str=""
    label: str=""
    note: str=""
    uid: str=field(default_factory=lambda:uuid4().hex)
    export_count: int=0
    legacy_source: str=""
    legacy_name: str=""
    legacy_kind: str=""
    legacy_points: tuple=()
    exchange_uid: str=""
    def __post_init__(self):
        if any(not math.isfinite(v) for v in (self.cx,self.cy,self.angle)):
            raise ValueError("invalid ROI coordinate")
        if type(self.width) is not int or type(self.height) is not int or min(self.width,self.height)<1:
            raise ValueError("ROI尺寸至少为1像素")
        if not -90<=self.angle<90:
            raise ValueError("angle must be normalized")
        for value,limit in ((self.group,80),(self.label,120),(self.note,500)):
            if not isinstance(value,str) or len(value)>limit:
                raise ValueError("ROI annotation too long or invalid")
        if not isinstance(self.uid,str) or len(self.uid)!=32 or any(c not in "0123456789abcdef" for c in self.uid):
            raise ValueError("invalid ROI identifier")
        if type(self.export_count) is not int or self.export_count<0:
            raise ValueError("invalid export count")
        for value,limit in ((self.legacy_source,512),(self.legacy_name,2048),(self.legacy_kind,100)):
            if not isinstance(value,str) or len(value)>limit:
                raise ValueError("invalid legacy annotation")
        if not isinstance(self.legacy_points,(tuple,list)) or len(self.legacy_points)>4096:
            raise ValueError("invalid legacy vertices")
        points=tuple(tuple(p) for p in self.legacy_points)
        if any(len(p)!=2 or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in p) for p in points):
            raise ValueError("invalid legacy vertices")
        object.__setattr__(self,"legacy_points",points)
        if not isinstance(self.exchange_uid,str) or (self.exchange_uid and (len(self.exchange_uid)!=32 or any(c not in "0123456789abcdef" for c in self.exchange_uid))):
            raise ValueError("invalid exchange identifier")
    def corners(self):
        c,s=direction(self.angle)
        return tuple((self.cx+x*c-y*s,self.cy+x*s+y*c) for x,y in
                     ((-self.width/2,-self.height/2),(self.width/2,-self.height/2),
                      (self.width/2,self.height/2),(-self.width/2,self.height/2)))

def make_roi(cx,cy,width,height,angle):
    if not all(math.isfinite(v) for v in (cx,cy,width,height,angle)) or min(width,height)<.5:
        raise ValueError("ROI过小或参数无效")
    w,h=int(math.floor(width+.5)),int(math.floor(height+.5))
    angle=(angle+90)%180-90
    if abs(angle)<1e-9:
        angle=0.
        # Integer source pixel edges allow exact non-resampled cropping.
        cx=math.floor(cx-w/2+.5)+w/2
        cy=math.floor(cy-h/2+.5)+h/2
    return ROI(cx,cy,w,h,angle)

def axis_um(info,angle):
    px,py=info.pixel_size_x_um,info.pixel_size_y_um
    if px is None or py is None:
        return None
    c,s=direction(angle)
    return math.hypot(px*c,py*s),math.hypot(px*s,py*c)

def physical_size(roi,info):
    scale=axis_um(info,roi.angle)
    return None if scale is None else (roi.width*scale[0],roi.height*scale[1])

def fixed_roi(cx,cy,width,height,angle,unit,info):
    if unit=="micrometres":
        scale=axis_um(info,angle)
        if scale is None:
            raise ValueError("缺少物理像素校准，不能按μm裁剪")
        width,height=width/scale[0],height/scale[1]
    elif unit!="pixels":
        raise ValueError("invalid ROI unit")
    return make_roi(cx,cy,width,height,angle)

def dragged_roi(a,b,width,height,angle):
    return make_roi((a[0]+b[0])/2,(a[1]+b[1])/2,width,height,angle)

def fits(roi,info):
    lv=info.levels[0]
    return all(-1e-8<=x<=lv.width+1e-8 and -1e-8<=y<=lv.height+1e-8 for x,y in roi.corners())

def native_region(roi,info):
    if roi.angle!=0:
        raise ValueError("旋转ROI需要显式重采样，不能作为原始像素裁剪")
    x,y=roi.cx-roi.width/2,roi.cy-roi.height/2
    if x!=round(x) or y!=round(y) or not fits(roi,info):
        raise ValueError("ROI does not match source pixel grid")
    return Region(0,int(x),int(y),roi.width,roi.height)

def extract_native(reader,roi,channels=None):
    return reader.read_region(native_region(roi,reader.info),channels)


def intersection_area(a,b):
    """Convex rectangle clipping in local source-pixel coordinates."""
    def local(roi):
        return [(x-a.cx,y-a.cy) for x,y in roi.corners()]
    def cross(u,v):
        return u[0]*v[1]-u[1]*v[0]
    def sub(u,v):
        return (u[0]-v[0],u[1]-v[1])
    polygon=local(a)
    clip=local(b)
    for i,p in enumerate(clip):
        q=clip[(i+1)%4]
        edge=sub(q,p)
        if not polygon:
            return 0.
        out=[]
        previous=polygon[-1]
        prev_side=cross(edge,sub(previous,p))
        for current in polygon:
            side=cross(edge,sub(current,p))
            if (side>=0)!=(prev_side>=0):
                t=prev_side/(prev_side-side)
                out.append((previous[0]+t*(current[0]-previous[0]),
                            previous[1]+t*(current[1]-previous[1])))
            if side>=0:
                out.append(current)
            previous,prev_side=current,side
        polygon=out
    if len(polygon)<3:
        return 0.
    area=abs(sum(cross(p,polygon[(i+1)%len(polygon)]) for i,p in enumerate(polygon)))/2
    return min(float(a.width*a.height),float(b.width*b.height),area)

def overlaps(candidate,existing):
    """Positive area only; touching edges are not duplicates."""
    result=[]
    for i,other in enumerate(existing):
        area=intersection_area(candidate,other)
        if area>1e-6:
            result.append((i,area/(candidate.width*candidate.height),area/(other.width*other.height)))
    return result
