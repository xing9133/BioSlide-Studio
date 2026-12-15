"""Immutable level-zero rectangles in pixel-edge coordinates.

Angle rotates source x-axis clockwise in image coordinates (y down).
Orientation modulo 180: geometry only, not an export pixel ordering.
"""
from dataclasses import dataclass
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
    def __post_init__(self):
        if any(not math.isfinite(v) for v in (self.cx,self.cy,self.angle)):
            raise ValueError("invalid ROI coordinate")
        if type(self.width) is not int or type(self.height) is not int or min(self.width,self.height)<1:
            raise ValueError("ROI尺寸至少为1像素")
        if not -90<=self.angle<90:
            raise ValueError("angle must be normalized")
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
