"""Optional multi-slide export of explicitly selected, already reviewed rectangles."""
from dataclasses import replace
from pathlib import Path
import json,re,tempfile,shutil
from .roi import ROI
from .roi_archive import source_signature,encode_archive
from .project_archive import validate_entry,check_target
from .display_recipe import parse_recipe
from .open_slide import open_slide,select_backend
from .roi_export import export_batch,channel_aliases,check_cancel

def safe_name(s):
    return re.sub(r"[^A-Za-z0-9_-]","_",s)[:60] or "slide"

def reader_options(sig,jar):
    backend=select_backend(sig["path"])
    if backend=="bioformats":
        if not jar or any(sig.get(k) is None for k in ("series","z","t")):
            raise ValueError("Bio-Formats JAR或场景索引缺失")
        return dict(jar=jar,series=sig["series"],z=sig["z"],t=sig["t"])
    if backend=="tiled-tiff":
        if sig.get("series") is None:raise ValueError("TIFF场景未核对")
        return dict(series=sig["series"])
    return {}

def selection(entry,uids):
    validate_entry(entry)
    if entry["archive"] is None or entry["view"] is None:raise ValueError("切片没有已保存的完整浏览状态")
    all_rows=[ROI(**r) for r in entry["archive"]["rois"]]
    ids=set(uids)
    if not ids or len(ids)!=len(uids):raise ValueError("未选择ROI或ID重复")
    rows=[r for r in all_rows if r.uid in ids]
    if len(rows)!=len(ids) or any(r.legacy_source for r in rows):
        raise ValueError("所选ROI缺失或属于历史保护区")
    return all_rows,rows

def run_batch(jobs,destination,*,jar=None,native=False,scale=True,labels=True,cancel=None,progress=None):
    """One reader at a time, no ROI transfer across slides, no silent skips.
    Publish entire batch only after successful export. Caller commits local counts.
    """
    jobs=list(jobs);dst=Path(destination)
    if dst.exists():raise FileExistsError(str(dst))
    if not 1<=len(jobs)<=500 or len({j["entry"]["path"] for j in jobs})!=len(jobs):
        raise ValueError("无效切片选择")
    selected=[selection(j["entry"],j["uids"]) for j in jobs]
    total=sum(len(rows) for _,rows in selected)
    if total>5000:raise ValueError("每批最多5000个ROI")
    check_cancel(cancel)
    temp=Path(tempfile.mkdtemp(prefix=".bioslide-multislide-",dir=dst.parent))
    updates=[];records=[];done=0
    try:
        for i,(job,(all_rows,rows)) in enumerate(zip(jobs,selected),1):
            check_cancel(cancel)
            entry=job["entry"];path=entry["path"];sig=entry["archive"]["source"]
            with open_slide(path,**reader_options(sig,jar)) as reader:
                if source_signature(path,reader)!=sig:
                    raise ValueError("切片身份已变化："+path)
                _,view,recipe=check_target(entry,path,reader)
                styles=bright=None
                channels=tuple(view["view"][4])
                if recipe is not None:
                    kind,style=parse_recipe(recipe,reader.info)
                    if kind=="fluorescence":styles=style
                    else:bright=style
                aliases=channel_aliases(reader.info,job.get("aliases"))
                folder=f"slide_{i:03d}_{safe_name(Path(path).stem)}"
                def report(n,count):
                    if progress is not None:progress(done+n,total)
                manifest=export_batch(reader,rows,temp/folder,source=path,native=native,expected_source=sig,
                     display=True,fmt="png",scale=scale,labels=labels,styles=styles,
                     brightfield=bright,channels=channels,aliases=aliases,cancel=cancel,progress=report)
                if source_signature(path,reader)!=sig:raise ValueError("导出期间源文件变化："+path)
                ids={r.uid for r in rows}
                updated=encode_archive(path,reader,[replace(r,export_count=r.export_count+1) if r.uid in ids else r for r in all_rows])
                updates.append({"path":path,"before":entry["archive"],"after":updated})
                records.append({"source":sig,"folder":folder,"manifest":folder+"/batch_manifest.json",
                                "roi_count":manifest["roi_count"]})
                done+=len(rows)
        summary={"format":"bioslide-multi-slide-export","version":1,"roi_count":total,
                 "slide_count":len(records),"records":records,"raw_included":native,
                 "display_format":"png","source_adjustments":"per-slide saved display recipe"}
        (temp/"multi_slide_manifest.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
        check_cancel(cancel)
        if dst.exists():raise FileExistsError(str(dst))
        temp.rename(dst)
        return updates,summary
    finally:
        if temp.exists():shutil.rmtree(temp)
