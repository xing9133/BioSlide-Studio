import json
from pathlib import Path
import uuid
import pytest
from bioslide.reader import SyntheticReader
from bioslide.roi import fixed_roi
from bioslide.annotation_exchange import export_portable,read_geojson
from bioslide.ssi import SSIClient,ssi_feature,plan_insert,verify_insert,write_copy,read_history,connect_or_start

def test_connect_or_start_only_launches_when_service_is_offline(tmp_path,monkeypatch):
    import bioslide.ssi as ssi
    exe=tmp_path/"SSI.exe";exe.write_bytes(b"fixture")
    launches=[]
    class Online:
        def __init__(self,url):self.url=url
        def version(self):return "1.2.0"
    monkeypatch.setattr(ssi,"SSIClient",Online)
    client=connect_or_start("http://127.0.0.1:5120",executable=exe,popen=lambda *a,**k:launches.append((a,k)))
    assert client.version()=="1.2.0" and launches==[]

    calls=[]
    class StartsSlowly:
        def __init__(self,url):self.url=url
        def version(self):
            calls.append(1)
            if len(calls)<3:raise ConnectionError("not ready")
            return "1.2.0"
    monkeypatch.setattr(ssi,"SSIClient",StartsSlowly)
    client=connect_or_start("http://127.0.0.1:5120",executable=exe,timeout=1,poll_interval=0,
                            popen=lambda *a,**k:launches.append((a,k)),sleep=lambda _:None)
    assert client.version()=="1.2.0"
    assert len(launches)==1

def test_payload_and_readback(tmp_path):
    with SyntheticReader(width=200,height=200) as r:
        roi=fixed_roi(100,100,20,40,37,"pixels",r.info)
        f=ssi_feature(roi)
        assert set(f["properties"])=={"Caption","Description","LineColor"}
        assert roi.uid in f["properties"]["Description"]
        empty={"type":"FeatureCollection","features":[]}
        req=plan_insert([roi],empty)
        ident=str(uuid.uuid4())
        after={"type":"FeatureCollection","features":[{**f,"id":ident}]}
        assert verify_insert(empty,after,req,[ident])["verified"]
        assert not plan_insert([roi],after)["features"]
        assert not verify_insert(after,empty,empty,[])["verified"]
        p=tmp_path/"from-ssi.geojson"
        p.write_text(json.dumps(after))
        rows,issues=read_geojson(p,r.info)
        assert not issues and rows[0].legacy_name==f["properties"]["Caption"]
        assert rows[0].exchange_uid==roi.uid

def test_local_only_and_routes(tmp_path):
    with pytest.raises(ValueError):
        SSIClient("http://example.com:8080")
    c=SSIClient("http://127.0.0.1:8080")
    calls=[]
    token=str(uuid.uuid4())
    def request(method,path,body=None):
        calls.append((method,path,body))
        return token if "/open/local/" in path else None
    c.request=request
    with c.slide(tmp_path/"x.mrxs",readonly=True) as t:
        assert t==token
    assert calls[0][0]=="POST" and calls[0][1].endswith("?readonly=true")
    assert calls[-1]==("DELETE",f"/slide/{token}/close",None)

def test_copy_only_roundtrip(tmp_path):
    from contextlib import contextmanager
    from dataclasses import replace
    source=tmp_path/"source.mrxs"
    source.write_bytes(b"slide")
    side=source.with_suffix("")
    side.mkdir()
    (side/"Slidedat.ini").write_text("[fixture]\nname=synthetic",encoding="utf-8")
    (side/"data.dat").write_bytes(b"original")
    with SyntheticReader(width=200,height=200) as r:
        roi=replace(fixed_roi(100,100,30,40,0,"pixels",r.info),label="肺泡",group="Control",note="SFTPC")
        backup=tmp_path/"archive.json"
        export_portable(backup,source,r,[roi])
    class Fake:
        def __init__(self):
            self.rows=[]
            self.opens=[]
        def version(self):
            return "mock-v1"
        @contextmanager
        def slide(self,p,readonly=True):
            self.opens.append((Path(p),readonly))
            yield "token"
        def properties(self,t):
            return {"Width":200,"Height":200}
        def annotations(self,t):
            return {"type":"FeatureCollection","features":list(self.rows)}
        def insert(self,t,payload):
            ids=[str(uuid.uuid4()) for f in payload["features"]]
            self.rows.extend({**f,"id":i} for f,i in zip(payload["features"],ids))
            return ids
    fake=Fake()
    dest=tmp_path/"copy"
    with pytest.raises(ValueError):
        write_copy(fake,source,backup,dest)
    assert not dest.exists()
    report=write_copy(fake,source,backup,dest,confirmed=True)
    assert report["verified"] and report["manual_viewer_check_required"]
    assert fake.opens==[(dest/source.name,False),(dest/source.name,True)]
    assert source.read_bytes()==b"slide" and (side/"data.dat").read_bytes()==b"original"
    assert (dest/"ssi_verification.json").exists()
    out=tmp_path/"history.geojson"
    read_history(fake,source,out)
    assert json.loads(out.read_text(encoding="utf-8"))["features"][0]["properties"]["Caption"]=="Control | 肺泡"


def test_dimension_mismatch_needs_exact_legacy_coordinate_anchor(tmp_path):
    from contextlib import contextmanager
    from dataclasses import replace
    from bioslide.roi import ROI
    source=tmp_path/"source.mrxs"
    source.write_bytes(b"slide")
    side=source.with_suffix("")
    side.mkdir()
    (side/"Slidedat.ini").write_text("[fixture]\nname=synthetic",encoding="utf-8")
    (side/"data.dat").write_bytes(b"original")
    with SyntheticReader(width=200,height=200) as r:
        anchor=ROI(80,90,40,30,label="anchor",legacy_source="CaseViewer fixture",
                   legacy_name="anchor",legacy_kind="polygon",
                   legacy_points=((60,75),(100,75),(100,105),(60,105)))
        roi=replace(fixed_roi(140,140,20,20,0,"pixels",r.info),label="new")
        backup=tmp_path/"anchored-archive.json"
        export_portable(backup,source,r,[anchor,roi])
    anchor_feature={"type":"Feature","id":str(uuid.uuid4()),
                    "geometry":{"type":"Polygon","coordinates":[[[60,75],[100,75],[100,105],[60,105],[60,75]]]},
                    "properties":{"Caption":"anchor","Description":"",
                                  "LineColor":{"Red":0,"Green":0,"Blue":255}}}
    class Fake:
        def __init__(self,with_anchor):
            self.rows=[anchor_feature] if with_anchor else []
            self.inserted=False
        def version(self): return "mock-v1"
        @contextmanager
        def slide(self,p,readonly=True): yield "token"
        def properties(self,t): return {"Width":201,"Height":201}
        def annotations(self,t): return {"type":"FeatureCollection","features":list(self.rows)}
        def insert(self,t,payload):
            self.inserted=True
            ids=[str(uuid.uuid4()) for _ in payload["features"]]
            self.rows.extend({**f,"id":i} for f,i in zip(payload["features"],ids))
            return ids
    fake=Fake(with_anchor=True)
    report=write_copy(fake,source,backup,tmp_path/"anchored-copy",confirmed=True)
    assert report["verified"]
    assert report["coordinate_anchor"]=={"caption":"anchor","vertex_count":4}
    assert report["bioslide_dimensions"]==[200,200]
    assert report["ssi_dimensions"]==[201,201]
    assert fake.inserted
    assert source.read_bytes()==b"slide" and (side/"data.dat").read_bytes()==b"original"

    no_anchor=Fake(with_anchor=False)
    with pytest.raises(ValueError):
        write_copy(no_anchor,source,backup,tmp_path/"unanchored-copy",confirmed=True)
    assert not no_anchor.inserted


def test_http_loopback_utf8(tmp_path):
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    import threading
    from bioslide.ssi import PREFIX,fetch_history
    token=str(uuid.uuid4())
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.respond()
        def do_POST(self):
            self.respond()
        def do_DELETE(self):
            self.respond()
        def respond(self):
            calls.append((self.command,self.path))
            if self.path==PREFIX+"/common/version":
                value="mock-v1"
            elif self.path.startswith(PREFIX+"/slide/open/local/"):
                value=token
            elif self.path==PREFIX+f"/slide/{token}/base_properties":
                value={"Width":200,"Height":200}
            elif self.path==PREFIX+f"/slide/{token}/annotations":
                value={"type":"FeatureCollection","features":[{"type":"Feature","properties":{"Caption":"肺泡"},"geometry":None}]}
            elif self.path==PREFIX+f"/slide/{token}/close":
                value=None
            else:
                self.send_error(404)
                return
            raw=json.dumps(value,ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def log_message(self,*args):
            pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    th=threading.Thread(target=server.serve_forever,daemon=True)
    th.start()
    try:
        client=SSIClient("http://127.0.0.1:"+str(server.server_port))
        assert client.version()=="mock-v1"
        data=fetch_history(client,tmp_path/"肺组织.mrxs")
        assert data["features"][0]["properties"]["Caption"]=="肺泡"
        assert "%E8%82%BA" in calls[1][1] and calls[1][1].endswith("?readonly=true")
        assert calls[-1][0]=="DELETE"
    finally:
        server.shutdown()
        server.server_close()
        th.join()
