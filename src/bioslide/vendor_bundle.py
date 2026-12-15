"""Local Bio-Formats companion identity for multi-file projects.
Uses the decoder's reported used files, not an independent proprietary parser.
"""
from pathlib import Path
import hashlib,json,re,stat
from .reader import ReaderError

MULTIFILE={".vsi",".xlef",".xlif",".aqproj",".tfcyto"}
TISSUEFAXS={".aqproj",".tfcyto"}
MAX_FILES=8192
MAX_META=16*1024*1024
META={".xml",".ini",".vsi",".xlef",".xlif",".aqproj",".tfcyto"}

def require_version(path,version):
    if Path(path).suffix.lower() not in TISSUEFAXS:return
    # 8.4 introduced TissueGnostics; use 8.5 as conservative supported candidate.
    m=re.match(r"^(\d+)\.(\d+)(?:\.|$)",str(version))
    if not m or tuple(map(int,m.groups()))<(8,5):
        raise ReaderError("TissueFAXS候选读取需要Bio-Formats 8.5或更新版本；请重启软件后选择对应JAR")

def fingerprint(path,used_files):
    p=Path(path).resolve()
    paths=[p]
    for raw in used_files:
        q=Path(raw)
        paths.append(q if q.is_absolute() else p.parent/q)
        if len(paths)>MAX_FILES+1:raise ReaderError("关联文件数量超过安全预算")
    found={}
    for q in paths:
        try:
            s=q.lstat()
            if q.is_symlink() or getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0) or not stat.S_ISREG(s.st_mode):
                raise ReaderError("关联文件不是普通本地文件："+q.name)
            q=q.resolve()
            if not q.is_relative_to(p.parent):
                raise ReaderError("关联文件位于项目目录之外；请保持完整原始项目目录")
            rel=q.relative_to(p.parent).as_posix()
            if rel in found:continue
            digest=None
            if q.suffix.lower() in META and s.st_size<=MAX_META:
                with q.open("rb") as f:raw=f.read(MAX_META+1)
                if len(raw)!=s.st_size:raise ReaderError("读取期间关联文件变化："+q.name)
                digest=hashlib.sha256(raw).hexdigest()
            found[rel]=[s.st_size,s.st_mtime_ns,digest]
        except OSError as exc:
            raise ReaderError("缺少关联文件或无法访问："+q.name) from exc
    if len(found)<2:raise ReaderError("未报告配套图像文件；不能确认多文件项目完整性")
    raw=json.dumps(found,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
    return {"scheme":"bioformats-used-files-stat-metadata-sha256-v1","count":len(found),"sha256":hashlib.sha256(raw).hexdigest()}
