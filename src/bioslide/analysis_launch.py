"""Explicit local launcher for independently installed analysis tools."""
from pathlib import Path
import subprocess
import os
from .analysis_bridge import ENGINES,verify_handoff

def launch_spec(engine,python,folder,adaptive_app=None):
    if engine not in ENGINES:raise ValueError("未知工作站")
    python=Path(os.path.abspath(Path(python).expanduser())) # preserve virtualenv symlink
    if not python.is_file() or not python.name.lower().startswith("python") or python.suffix.lower() in (".bat",".cmd",".ps1",".sh"):
        raise ValueError("请选择可信本机Python解释器，不是脚本或启动批处理")
    root=Path(folder).resolve()
    manifest=root/"handoff.json"
    if not manifest.is_file():raise ValueError("交接清单不存在")
    if engine=="quant-pro":
        return [str(python),"-I","-m","bioimage_quant.modern_ui","--bioslide-handoff",str(manifest)],str(python.parent)
    if not adaptive_app:raise ValueError("请选择Adaptive Lab的app.py")
    app=Path(adaptive_app).expanduser().resolve()
    if not app.is_file() or app.name!="app.py":raise ValueError("请选择Adaptive Lab仓库内的app.py")
    if not (app.parent/"native_dialog.py").is_file() or not (app.parent/"bioslide_receive.py").is_file():
        raise ValueError("Adaptive Lab目录缺少新版接收模块，请先更新源码")
    return [str(python),str(app),"--bioslide-handoff",str(manifest)],str(app.parent)

def launch_receiver(engine,python,folder,adaptive_app=None):
    meta=verify_handoff(folder)
    if meta["engine"]!=engine:raise ValueError("交接包目标与工作站不一致")
    argv,cwd=launch_spec(engine,python,folder,adaptive_app)
    return subprocess.Popen(argv,cwd=cwd,shell=False)
