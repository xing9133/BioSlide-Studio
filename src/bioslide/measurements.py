"""Independent user-drawn geometric measurements in level-zero coordinates."""
from dataclasses import dataclass,field,asdict
from uuid import uuid4
from pathlib import Path
import csv,json,math,re
from .roi_measurements import _text
from .roi_archive import source_signature
from .result_registry import index_key

MAX_POINTS=256
MAX_RECORDS=500

def cross(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])

def intersects(a,b,c,d):
    def on(a,b,p):
        return min(a[0],b[0])<=p[0]<=max(a[0],b[0]) and min(a[1],b[1])<=p[1]<=max(a[1],b[1])
    x,y,z,w=cross(a,b,c),cross(a,b,d),cross(c,d,a),cross(c,d,b)
    return ((x>0>y or y>0>x) and (z>0>w or w>0>z)) or any(
        q==0 and on(i,j,k) for q,i,j,k in ((x,a,b,c),(y,a,b,d),(z,c,d,a),(w,c,d,b)))

def area(points):
    # Translate origin to reduce cancellation for small regions on large slides.
    a=points[0]
    return abs(math.fsum(cross(a,b,c) for b,c in zip(points[1:],points[2:])))/2

@dataclass(frozen=True)
class Measurement:
    kind:str
    points:tuple
    label:str=""
    group:str=""
    note:str=""
    uid:str=field(default_factory=lambda:uuid4().hex)

    def __post_init__(self):
        if self.kind not in ("line","polygon"):raise ValueError("未知测量类型")
        if not isinstance(self.points,(tuple,list)) or not (2<=len(self.points)<=MAX_POINTS):raise ValueError("无效顶点数量")
        if any(not isinstance(p,(tuple,list)) or len(p)!=2 or any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>1e12 for x in p) for p in self.points):
            raise ValueError("无效测量坐标")
        pts=tuple(tuple(float(x) for x in p) for p in self.points)
        object.__setattr__(self,"points",pts)
        if len(set(pts))!=len(pts):raise ValueError("顶点重复")
        if self.kind=="line" and len(pts)!=2:raise ValueError("直线需要两个端点")
        if self.kind=="polygon":
            n=len(pts)
            if n<3 or area(pts)<=0:raise ValueError("多边形面积为零或顶点不足")
            for i in range(n):
                a,b,c=pts[i-1],pts[i],pts[(i+1)%n]
                if cross(a,b,c)==0 and (a[0]-b[0])*(c[0]-b[0])+(a[1]-b[1])*(c[1]-b[1])>0:
                    raise ValueError("多边形边回折重叠")
                for j in range(i+2,n):
                    if i==0 and j==n-1:continue
                    if intersects(pts[i],pts[(i+1)%n],pts[j],pts[(j+1)%n]):
                        raise ValueError("多边形自交，请重新绘制")
        for s,n in ((self.label,120),(self.group,80),(self.note,500)):
            if not isinstance(s,str) or len(s)>n:raise ValueError("测量标注过长")
        if not isinstance(self.uid,str) or not re.fullmatch(r"[0-9a-f]{32}",self.uid):raise ValueError("无效测量ID")

def validate(rows,info):
    if not isinstance(rows,(list,tuple)) or len(rows)>MAX_RECORDS:raise ValueError("测量记录超出限制")
    if len({r.uid for r in rows})!=len(rows):raise ValueError("重复测量ID")
    lv=info.levels[0]
    if any(not (0<=x<=lv.width and 0<=y<=lv.height) for r in rows for x,y in r.points):
        raise ValueError("测量点超出切片")
    return list(rows)

def metrics(row,info):
    validate([row],info)
    pts=row.points
    edges=list(zip(pts,pts[1:]))
    if row.kind=="polygon":edges.append((pts[-1],pts[0]))
    px=sum(math.dist(a,b) for a,b in edges)
    sx,sy=info.pixel_size_x_um,info.pixel_size_y_um
    physical=None if sx is None or sy is None else sum(math.hypot((b[0]-a[0])*sx,(b[1]-a[1])*sy) for a,b in edges)
    ap=area(pts) if row.kind=="polygon" else None
    return {"length_px":px if row.kind=="line" else None,
            "length_um":physical if row.kind=="line" else None,
            "perimeter_px":px if row.kind=="polygon" else None,
            "perimeter_um":physical if row.kind=="polygon" else None,
            "area_px2":ap,"area_um2":None if ap is None or sx is None or sy is None else ap*sx*sy}

def key(sig):
    return index_key(sig).replace("analysis_receipts/","measurements/",1)

def encode(rows,info):
    return [asdict(r) for r in validate(rows,info)]

def decode(data,info):
    if not isinstance(data,list) or len(data)>MAX_RECORDS:raise ValueError("无效测量档案")
    return validate([Measurement(**r) for r in data],info)

def merge(old,new,info):
    rows=list(old);known={r.uid:r for r in rows}
    for r in new:
        if r.uid in known:
            if known[r.uid]!=r:raise ValueError("测量ID冲突，未覆盖")
        else:
            rows.append(r);known[r.uid]=r
    return validate(rows,info)

def summary(row,info):
    m=metrics(row,info)
    if row.kind=="line":
        return f"{m['length_um']:.3f} μm" if m["length_um"] is not None else f"{m['length_px']:.3f} px"
    return (f"{m['area_um2']:.3f} μm² / {m['perimeter_um']:.3f} μm" if m["area_um2"] is not None
            else f"{m['area_px2']:.3f} px² / {m['perimeter_px']:.3f} px")

def write_csv(path,rows,info,source):
    validate(rows,info)
    if not rows:raise ValueError("无测量记录")
    records=[{"source":_text(source),"uid":r.uid,"kind":r.kind,"group":_text(r.group),"label":_text(r.label),
              "note":_text(r.note),"vertices_level0":json.dumps(r.points),**metrics(r,info)} for r in rows]
    with Path(path).open("x",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(records[0]));writer.writeheader();writer.writerows(records)
