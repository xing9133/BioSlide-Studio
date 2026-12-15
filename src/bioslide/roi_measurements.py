"""Calibrated rectangle geometry, not tissue segmentation measurements."""
import csv
from pathlib import Path
from .roi import physical_size,fits

def roi_metrics(roi,info):
    size=physical_size(roi,info)
    # Scaling the 2D coordinate system changes area by its determinant,
    # not the product of rotated side lengths if pixels are anisotropic.
    return {"width_px":roi.width,"height_px":roi.height,
            "area_px2":roi.width*roi.height,"perimeter_px":2*(roi.width+roi.height),
            "width_um":None if size is None else size[0],
            "height_um":None if size is None else size[1],
            "area_um2":None if size is None else roi.width*roi.height*info.pixel_size_x_um*info.pixel_size_y_um,
            "perimeter_um":None if size is None else 2*(size[0]+size[1]),
            "geometry_kind":"historical_protection_bbox" if roi.legacy_source else "source_rectangle"}

def _text(s):
    s=str(s)
    # Prevent spreadsheet formula interpretation of user-provided strings.
    return "'"+s if s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\t","\r","\n")) else s

def write_roi_csv(path,rois,info,*,source=""):
    rows=[]
    for r in rois:
        if not fits(r,info):
            raise ValueError("ROI越界")
        rows.append({"source":_text(source),"uid":r.uid,"group":_text(r.group),
                     "label":_text(r.label),"note":_text(r.note),"cx_px":r.cx,"cy_px":r.cy,
                     "angle_deg":r.angle,"export_count":r.export_count,**roi_metrics(r,info)})
    if not rows:
        raise ValueError("无ROI")
    with Path(path).open("x",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
