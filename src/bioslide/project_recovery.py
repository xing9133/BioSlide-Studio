"""Local crash-recovery snapshot, separate from user-authored projects."""
import hashlib,os,tempfile
from pathlib import Path
from uuid import uuid4
from .project_archive import project_bytes,load_project

class Recovery:
    def __init__(self,folder):
        self.folder=Path(folder).resolve()
        self.path=self.folder/("recovery-"+uuid4().hex+".bioslide")
        self.digest=None

    def save(self,entries):
        raw=project_bytes(entries)
        digest=hashlib.sha256(raw).hexdigest()
        self.folder.mkdir(parents=True,exist_ok=True)
        if self.path.exists():
            if self.digest is None:raise FileExistsError("恢复文件已存在")
            # Refuse to replace a snapshot edited outside this session.
            with self.path.open("rb") as f:
                old=f.read(64*1024*1024+1)
            if hashlib.sha256(old).hexdigest()!=self.digest:raise ValueError("恢复快照被外部修改")
            if digest==self.digest:return False
        elif self.digest is not None:
            raise ValueError("恢复快照被移动或删除")
        fd,name=tempfile.mkstemp(prefix=".recovery-",suffix=".tmp",dir=self.folder)
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(raw);f.flush();os.fsync(f.fileno())
            os.replace(name,self.path)
            self.digest=digest
            return True
        finally:
            Path(name).unlink(missing_ok=True)

    def read(self):
        return load_project(self.path)
