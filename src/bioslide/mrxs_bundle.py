"""Conservative MIRAX multi-file preflight and metadata identity.

Not an MRXS parser or a full image-content hash. OpenSlide remains the decoder.
"""
from pathlib import Path
import hashlib,json,os,stat
from .reader import ReaderError

MAX_FILES=4096
MAX_INI=8*1024*1024

def _plain(p,kind):
    try:
        s=p.lstat()
    except OSError as exc:
        raise ReaderError(f"MRXS缺少配套文件或无法访问：{p.name}") from exc
    if p.is_symlink() or getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
        raise ReaderError("MRXS不支持符号链接或重解析点："+p.name)
    if not (stat.S_ISDIR(s.st_mode) if kind=="dir" else stat.S_ISREG(s.st_mode)):
        raise ReaderError("MRXS配套路径类型错误："+p.name)
    return s

def fingerprint(path):
    source=Path(path)
    if source.suffix.lower()!=".mrxs":raise ReaderError("不是MRXS主文件")
    _plain(source,"file")
    side=source.with_suffix("")
    _plain(side,"dir")
    ini=side/"Slidedat.ini"
    s=_plain(ini,"file")
    if not 0<s.st_size<=MAX_INI:raise ReaderError("Slidedat.ini为空或超出读取预算")
    # No assumption about proprietary index/data filenames. Decoder checks structure.
    files=[]
    stack=[side]
    visited=0
    while stack:
        folder=stack.pop()
        _plain(folder,"dir")
        with os.scandir(folder) as entries:
            for e in entries:
                visited+=1
                if visited>MAX_FILES:raise ReaderError("MRXS配套目录文件数量超出预算")
                p=Path(e.path)
                if e.is_dir(follow_symlinks=False):
                    _plain(p,"dir");stack.append(p)
                else:
                    s=_plain(p,"file")
                    files.append([p.relative_to(side).as_posix(),s.st_size,s.st_mtime_ns])
    if len(files)<2:raise ReaderError("MRXS配套目录不完整；请保留原始索引及数据文件")
    with ini.open("rb") as f:raw=f.read(MAX_INI+1)
    if not 0<len(raw)<=MAX_INI:raise ReaderError("Slidedat.ini读取失败")
    payload={"files":sorted(files),"ini_sha256":hashlib.sha256(raw).hexdigest()}
    return {"scheme":"mrxs-sidecar-stat-ini-sha256-v1","count":len(files),
            "sha256":hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()}
