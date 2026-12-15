import csv
import math
import pytest
from dataclasses import replace
from bioslide.reader import SlideInfo,Level
from bioslide.roi import fixed_roi
from bioslide.roi_measurements import roi_metrics,write_roi_csv

def test_anisotropic_rotated_area(tmp_path):
    info=SlideInfo((Level(1000,1000),),("A",),"uint16",.25,.5)
    r=replace(fixed_roi(300,300,100,50,45,"pixels",info),group="Control",note="=1+1")
    m=roi_metrics(r,info)
    assert m["area_um2"]==625
    assert m["perimeter_um"]==pytest.approx(2*150*math.sqrt((.25**2+.5**2)/2))
    assert m["area_um2"]!=pytest.approx(m["width_um"]*m["height_um"])
    assert roi_metrics(replace(r,legacy_source="legacy"),info)["geometry_kind"]=="historical_protection_bbox"
    path=tmp_path/"roi.csv"
    write_roi_csv(path,[r],info,source="肺泡")
    with path.open(encoding="utf-8-sig",newline="") as f:
        row=next(csv.DictReader(f))
    assert row["source"]=="肺泡" and row["note"]=="'=1+1"
    with pytest.raises(FileExistsError):
        write_roi_csv(path,[r],info)

def test_uncalibrated():
    info=SlideInfo((Level(100,100),),("A",),"uint8")
    r=fixed_roi(50,50,20,30,0,"pixels",info)
    m=roi_metrics(r,info)
    assert m["area_px2"]==600 and m["perimeter_px"]==100
    assert m["area_um2"] is None and m["perimeter_um"] is None
