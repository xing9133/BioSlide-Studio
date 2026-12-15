"""Local viewing preferences; no image pixels or remote storage."""
import math
from pathlib import Path
from .magnification import ZOOM_MIN,ZOOM_MAX

DEFAULT_KEYS={"打开":"Ctrl+O","打开文件夹":"Ctrl+Shift+O","适应窗口":"F",
              "100% 像素":"1","放大":"+","缩小":"-","水平翻转":"H",
              "垂直翻转":"V","方向复位":"R"}

def signature(path,reader):
    p=Path(path)
    stat=p.stat()
    lv=reader.info.levels[0]
    record={"path":str(p.resolve()),"size":stat.st_size,"mtime_ns":stat.st_mtime_ns,
            "width":lv.width,"height":lv.height,"channels":list(reader.info.channels),
            "series":getattr(reader,"series",None),"z":getattr(reader,"z",None),
            "t":getattr(reader,"t",None)}
    if p.suffix.lower()==".mrxs":
        from .mrxs_bundle import fingerprint
        from .reader import ReaderError
        try:
            record["bundle"]=fingerprint(p)
        except ReaderError as exc:
            raise ValueError(str(exc)) from exc
        if getattr(reader,"opening_bundle",record["bundle"])!=record["bundle"]:
            raise ValueError("MRXS配套目录在打开后发生变化")
    else:
        from .vendor_bundle import MULTIFILE,fingerprint
        if p.suffix.lower() in MULTIFILE and hasattr(reader,"used_files"):
            from .reader import ReaderError
            try:record["bundle"]=fingerprint(p,reader.used_files)
            except ReaderError as exc:raise ValueError(str(exc)) from exc
            if getattr(reader,"opening_bundle",None)!=record["bundle"]:
                raise ValueError("多文件项目在打开后发生变化")
    return record

def encode_view(path,reader,state,dpr):
    center,zoom,angle,channels,fx,fy=state
    return {"version":1,"source":signature(path,reader),
            "view":[center.x(),center.y(),zoom*dpr,angle,list(channels),fx,fy]}

def decode_view(path,reader,record,dpr):
    if record.get("version")!=1 or record.get("source")!=signature(path,reader):
        return None
    x,y,zoom,angle,channels,fx,fy=record["view"]
    if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
               for v in (x,y,zoom,angle,dpr)):
        return None
    if dpr<=0 or not ZOOM_MIN<=zoom<=ZOOM_MAX or not -180<=angle<=180:
        return None
    if not isinstance(channels,list) or len(channels) not in (1,3) or any(
            type(c) is not int or not 0<=c<len(reader.info.channels) for c in channels):
        return None
    if len(set(channels))!=len(channels) or type(fx) is not bool or type(fy) is not bool:
        return None
    return x,y,zoom/dpr,angle,tuple(channels),fx,fy
