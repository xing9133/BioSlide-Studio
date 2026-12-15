import json
from pathlib import Path
import numpy as np
import pytest
import tifffile
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.analysis_bridge import prepare_handoff,sha256_file
from bioslide.analysis_results import import_results,load_mask

def write(p,obj):
    p.write_text(json.dumps(obj),encoding="utf-8")

def test_quant_return_and_mask(tmp_path):
    source=tmp_path/"s.tif";source.write_bytes(b"fixture")
    with SyntheticReader(width=100,height=100) as reader:
        roi=fixed_roi(50,50,20,20,0,"pixels",reader.info)
        h=tmp_path/"handoff";m=prepare_handoff(reader,[roi],h,source=source,engine="quant-pro",mode="native-yx")
        result=tmp_path/"result";result.mkdir();case=result/"case_00001";case.mkdir()
        write(result/"job.json",{"schema":1,"assay":"probe_intensity","cases":[{"field":roi.uid,"group":"G","replicate":"mouse1"}]})
        write(result/"batch_log.json",{"schema":1,"assay":"probe_intensity"})
        tifffile.imwrite(case/"labels.tif",np.ones((20,20),np.uint16))
        report={"schema":1,"field":roi.uid,"group":"G","replicate":"mouse1","assay":"probe_intensity","algorithm":"fixture","software_version":"test","reviewed":False,"sources":{"image":{"sha256":m["fields"][0]["files"][0]["sha256"]}},"outputs":{"labels.tif":sha256_file(case/"labels.tif")},"metrics":{"MFI":123}}
        write(case/"manifest.json",report)
        rows=import_results(h,result,source,reader,[roi])
        assert rows[0].metrics["MFI"]==123 and rows[0].review=="unreviewed"
        from bioslide.result_registry import receipt,recheck,merge_receipts
        entry=receipt(h,result,rows)
        assert merge_receipts([entry],[entry])==[entry]
        assert recheck([entry],source,reader,[roi])== (rows,[])
        legacy={k:v for k,v in entry.items() if k!="manifest_sha256"}
        assert merge_receipts([legacy],[entry])==[entry]
        altered={**report,"extra_note":"changed manifest only"}
        write(case/"manifest.json",altered)
        valid,issues=recheck([entry],source,reader,[roi])
        assert not valid and "清单发生变化" in issues[0]
        write(case/"manifest.json",report)
        assert recheck([entry],source,reader,[roi])==(rows,[])
        assert np.all(load_mask(rows[0],"labels.tif",alpha=255)[...,3]==255)
        assert np.all(load_mask(rows[0],"labels.tif")[...,3]==105)
        from dataclasses import replace
        with pytest.raises(ValueError):import_results(h,result,source,reader,[replace(roi,cx=51)])
        (case/"labels.tif").write_bytes(b"bad")
        with pytest.raises(ValueError):load_mask(rows[0],"labels.tif")
        with pytest.raises(ValueError):import_results(h,result,source,reader,[roi])
        restored,issues=recheck([entry],source,reader,[roi])
        assert not restored and issues

def test_adaptive_return_matches_hash_not_order(tmp_path):
    import csv
    from PIL import Image
    source=tmp_path/"s.tif";source.write_bytes(b"fixture")
    with SyntheticReader(width=150,height=150) as reader:
        a=fixed_roi(30,30,20,20,0,"pixels",reader.info)
        b=fixed_roi(100,100,20,20,0,"pixels",reader.info)
        h=tmp_path/"handoff";m=prepare_handoff(reader,[a,b],h,source=source,engine="adaptive-lab",mode="native-yx")
        result=tmp_path/"result";result.mkdir();(result/"algorithm.py").write_text("# fixture")
        folder=result/"001";folder.mkdir()
        Image.fromarray(np.ones((20,20),np.uint8)*255).save(folder/"A-mask.png")
        digest=m["fields"][1]["files"][0]["sha256"]
        write(folder/"field.json",{"source_sha256":{"A":digest},"shape":[20,20],"output_sha256":{"A-mask.png":sha256_file(folder/"A-mask.png")}})
        with (result/"summary.csv").open("w",encoding="utf-8",newline="") as f:
            row={"field":"001","status":"OK","A_input_sha256":digest,"field_record_sha256":sha256_file(folder/"field.json"),"A_field_mfi_raw":"200"}
            writer=csv.DictWriter(f,fieldnames=list(row));writer.writeheader();writer.writerow(row)
        write(result/"provenance.json",{"schema":1,"status":"COMPLETE","version":"test","source_sha256":sha256_file(result/"algorithm.py"),"summary_sha256":sha256_file(result/"summary.csv"),"expected_fields":1})
        rows=import_results(h,result,source,reader,[a,b])
        assert rows[0].field_id==b.uid
        assert rows[0].metrics["A_field_mfi_raw"]=="200"
        assert load_mask(rows[0],"A-mask.png").shape==(20,20,4)
