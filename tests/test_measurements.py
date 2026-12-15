import csv
import pytest
from bioslide.reader import SlideInfo,Level,SyntheticReader
from bioslide.measurements import Measurement,metrics,merge,encode,decode,write_csv
from dataclasses import replace

def test_line_and_polygon_anisotropic(tmp_path):
    info=SlideInfo((Level(1000,1000),),("A",),"uint16",.25,.5)
    r=Measurement("line",((100,100),(103,104)),label="肺泡")
    assert metrics(r,info)["length_px"]==5
    assert metrics(r,info)["length_um"]==pytest.approx((.75**2+2**2)**.5)
    p=Measurement("polygon",((100,100),(120,100),(120,110),(100,110)),note="=1+1")
    m=metrics(p,info)
    assert m["area_px2"]==200 and m["area_um2"]==25 and m["perimeter_um"]==20
    assert decode(encode([r,p],info),info)==[r,p]
    assert merge([r],[r,p],info)==[r,p]
    with pytest.raises(ValueError):merge([r],[replace(r,label="different")],info)
    f=tmp_path/"measure.csv";write_csv(f,[r,p],info,"sample")
    with f.open(encoding="utf-8-sig",newline="") as stream:rows=list(csv.DictReader(stream))
    assert rows[0]["label"]=="肺泡" and rows[1]["note"]=="'=1+1"
    with pytest.raises(FileExistsError):write_csv(f,[r],info,"sample")

def test_invalid_polygon_and_uncalibrated():
    info=SlideInfo((Level(100,100),),("A",),"uint8")
    for points in (((0,0),(10,10),(0,10),(10,0)),((0,0),(10,0),(5,0),(5,5)),((0,0),(1,1),(2,2))):
        with pytest.raises(ValueError):Measurement("polygon",points)
    with pytest.raises(ValueError):metrics(Measurement("line",((0,0),(200,0))),info)
    assert metrics(Measurement("line",((0,0),(3,4))),info)["length_um"] is None

def test_project_measurements(tmp_path):
    from bioslide.project_archive import save_project,load_project
    from bioslide.roi_archive import encode_archive
    f=tmp_path/"a.tif";f.write_bytes(b"fixture")
    with SyntheticReader(width=100,height=100) as r:
        row=Measurement("line",((10,10),(30,30)))
        e={"path":str(f.resolve()),"archive":encode_archive(f,r,[]),"view":None,"recipe":None,"measurements":encode([row],r.info)}
        out=tmp_path/"test.bioslide";save_project(out,[e])
        assert decode(load_project(out)[0]["measurements"],r.info)==[row]
