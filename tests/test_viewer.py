import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import numpy as np
import pytest
import tifffile

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPointF
from bioslide.viewer import MainWindow,preview_rgb
from bioslide.reader import SyntheticReader,Region
from bioslide.open_slide import open_slide


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def drain(canvas):
    from PySide6.QtTest import QTest
    import time
    deadline=time.monotonic()+20
    while canvas.busy and time.monotonic()<deadline:
        canvas.load_next()
        QTest.qWait(5)
    assert not canvas.busy
    assert not canvas.message


def test_preview_fixed_range():
    a=np.array([[[0,32768,65535]]],dtype=np.uint16)
    out=preview_rgb(a)
    assert out.shape==(1,3,3)
    assert out[0,:,0].tolist()==[0,128,255]
    assert a[0,0,1]==32768


def test_historical_roi_cannot_be_overridden(app):
    from dataclasses import replace
    from bioslide.roi import ROI
    w=MainWindow()
    try:
        w.attach(SyntheticReader(width=512,height=512),'demo')
        historical=ROI(100,100,80,80,legacy_source='OlyVIA:verified')
        w.canvas.rois=[historical]
        w.canvas.allow_overlap_once=True
        with pytest.raises(ValueError,match='历史保护区'):
            w.canvas.add_roi(ROI(100,100,10,10),allow_overlap=True)
        assert w.canvas.rois==[historical]
    finally:w.close()


def test_olyvia_copy_export_menu_is_available(app):
    w=MainWindow()
    try:
        assert any('OlyVIA 可读 VSI 副本' in action.text() for action in w.history_menu.actions())
        assert w.save_vsi_action.shortcut().toString()=='Ctrl+S'
        assert w.save_vsi_action in w.history_menu.actions()
    finally:w.close()


def test_all_channel_brightness_respects_lock(app):
    w=MainWindow()
    try:
        w.attach(SyntheticReader(width=512,height=512),'demo')
        panel=w.fluorescence_panel
        before=panel.styles
        w.brighten_all_channels()
        assert panel.mode.isChecked() and panel.styles!=before
        assert all(s.gamma==1.3 for s in panel.styles)
        panel.lock.setChecked(True)
        locked=panel.styles
        w.brighten_all_channels()
        assert panel.styles==locked
    finally:w.close()


def test_synthetic_viewport(app):
    w=MainWindow()
    w.show()
    app.processEvents()
    w.demo()
    c=w.canvas
    drain(c)
    assert c.regions and c.cache.used_bytes>0
    p=QPointF(100,80)
    anchor=c.image_at(p)
    c.zoom_at(2,p)
    assert (c.image_at(p)-anchor).manhattanLength()<1e-7
    c.native_zoom()
    assert c.zoom*c.devicePixelRatioF()==pytest.approx(1)
    c.set_channels([1])
    drain(c)
    assert c.channels==(1,)
    assert not c.grab().isNull()
    old=c.reader
    w.close()
    assert old._closed and c.reader is None


def test_real_tiff_gui(app,tmp_path):
    pytest.importorskip("zarr")
    path=tmp_path/"pyramid.tif"
    a=np.arange(256*320,dtype=np.uint16).reshape(256,320)
    with tifffile.TiffWriter(path) as t:
        t.write(a,tile=(32,32),compression="deflate",subifds=1)
        t.write(a[::2,::2],tile=(32,32),compression="deflate",subfiletype=1)
    w=MainWindow()
    w.show()
    app.processEvents()
    w.attach(open_slide(path),path)
    drain(w.canvas)
    r=w.canvas.regions[0]
    lv=a if r.level==0 else a[::2,::2]
    expected=preview_rgb(lv[r.y:r.y+r.height,r.x:r.x+r.width][None])
    np.testing.assert_array_equal(w.canvas.cache.get((r,(0,))),expected)
    assert not w.canvas.grab().isNull()
    w.close()


@pytest.mark.skipif(not os.environ.get("BIOSLIDE_SVS"),reason="real SVS not configured")
def test_real_svs_gui(app):
    path=os.environ["BIOSLIDE_SVS"]
    w=MainWindow()
    w.show()
    app.processEvents()
    w.attach(open_slide(path),path)
    drain(w.canvas)
    assert w.canvas.channels==(0,1,2)
    assert w.canvas.cache.used_bytes>0
    assert not w.canvas.grab().isNull()
    w.close()


def test_rotation_anchor_and_fit(app):
    w=MainWindow()
    w.show()
    app.processEvents()
    w.demo()
    c=w.canvas
    c.set_angle(37)
    c.fit()
    p=QPointF(137,95)
    original=c.image_at(p)
    assert (c.screen_at(original)-p).manhattanLength()<1e-7
    c.zoom_at(1.5,p)
    assert (c.image_at(p)-original).manhattanLength()<1e-7
    drain(c)
    assert not c.grab().isNull()
    w.close()


def test_multi_file_state(app,tmp_path):
    pytest.importorskip("zarr")
    paths=[tmp_path/"a.tif",tmp_path/"b.tif"]
    for i,path in enumerate(paths):
        tifffile.imwrite(path,np.full((80,100),i+1,dtype=np.uint16),tile=(16,16))
    w=MainWindow()
    w.show()
    app.processEvents()
    assert len(w.add_paths([tmp_path]))==2
    w.add_paths(paths)
    assert w.files.count()==2
    w.open_path(paths[0])
    c=w.canvas
    c.set_angle(31)
    c.zoom_at(1.4,QPointF(90,70))
    saved=c.view_state()
    old=c.reader
    w.open_path(paths[1])
    assert old._closed and c.angle==0
    w.open_path(paths[0])
    restored=c.view_state()
    assert (restored[0]-saved[0]).manhattanLength()<1e-7
    assert restored[1:]==saved[1:]
    assert w.angle_box.value()==31
    drain(c)
    w.close()


def test_flip_navigation_and_scale(app):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    w=MainWindow()
    w.show()
    app.processEvents()
    w.demo()
    c=w.canvas
    c.set_angle(37)
    c.toggle_flip("x")
    c.toggle_flip("y")
    p=QPointF(140,95)
    image=c.image_at(p)
    assert (c.screen_at(image)-p).manhattanLength()<1e-7
    c.zoom_at(1.5,p)
    assert (c.image_at(p)-image).manhattanLength()<1e-7
    drain(c)
    assert w.navigator.image is not None
    target=w.navigator.target()
    QTest.mouseClick(w.navigator,Qt.MouseButton.LeftButton,pos=target.center().toPoint())
    assert c.center.x()==pytest.approx(2048,abs=4096/max(1,target.width())*2)
    assert c.center.y()==pytest.approx(1536,abs=3072/max(1,target.height())*2)
    c.reset_orientation()
    assert not c.flip_x and not c.flip_y and c.angle==0
    drain(c)
    w.close()


def test_free_magnification_and_wheel(app):
    from PySide6.QtCore import QPoint,Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    w=MainWindow()
    w.show()
    app.processEvents()
    reader=SyntheticReader(width=4096,height=3072)
    reader.objective_power=40.0  # explicit synthetic calibration for UI test only
    w.attach(reader,"synthetic 40x")
    c=w.canvas
    assert w.mag_box.isEnabled()
    w.mag_box.setFocus()
    w.mag_box.selectAll()
    QTest.keyClicks(w.mag_box,"63.25")
    QTest.keyClick(w.mag_box,Qt.Key.Key_Return)
    assert c.zoom*c.devicePixelRatioF()==pytest.approx(63.25/40)
    assert float(w.mag_box.text())==pytest.approx(63.25)
    pos=QPointF(100,80)
    anchor=c.image_at(pos)
    for mods,factor in [(Qt.KeyboardModifier.NoModifier,1.25),(Qt.KeyboardModifier.ControlModifier,1.05)]:
        previous=c.zoom
        ev=QWheelEvent(pos,pos,QPoint(0,0),QPoint(0,120),Qt.MouseButton.NoButton,mods,Qt.ScrollPhase.NoScrollPhase,False)
        QApplication.sendEvent(c,ev)
        assert c.zoom==pytest.approx(previous*factor)
        assert (c.image_at(pos)-anchor).manhattanLength()<1e-7
        assert float(w.mag_box.text())==pytest.approx(c.zoom*c.devicePixelRatioF()*40)
    before=c.zoom
    assert not w.set_magnification("0")
    assert not w.set_magnification("9999999")
    assert c.zoom==before
    assert w.set_magnification(63)
    assert c.zoom*c.devicePixelRatioF()==pytest.approx(63/40)
    w.demo()
    assert not w.mag_box.isEnabled()
    assert all(not a.isEnabled() for _,a in w.mag_actions)
    w.close()


def test_preferences_and_persistent_view(app,tmp_path):
    from PySide6.QtCore import QSettings,Qt
    from bioslide.preferences import DEFAULT_KEYS
    settings=QSettings(str(tmp_path/"prefs.ini"),QSettings.Format.IniFormat)
    settings.setValue("remember_views",True)
    settings.setValue("pan_button","middle")
    settings.setValue("wheel_inverted",True)
    path=tmp_path/"sample.tif"
    tifffile.imwrite(path,np.ones((80,100),dtype=np.uint16),tile=(16,16))
    w=MainWindow(settings=settings)
    w.show()
    app.processEvents()
    assert w.canvas.pan_button==Qt.MouseButton.MiddleButton
    assert w.canvas.wheel_inverted
    keys=dict(DEFAULT_KEYS)
    keys["打开"]="Ctrl+Alt+O"
    assert w.apply_shortcuts(keys)
    keys["放大"]=keys["打开"]
    assert not w.apply_shortcuts(keys)
    w.open_path(path)
    w.canvas.set_angle(37)
    w.canvas.toggle_flip("x")
    w.canvas.zoom_at(1.3,QPointF(100,80))
    saved=w.canvas.view_state()
    w.close()
    settings.sync()
    other=MainWindow(settings=settings)
    other.show()
    app.processEvents()
    other.open_path(path)
    actual=other.canvas.view_state()
    assert (actual[0]-saved[0]).manhattanLength()<1e-7
    assert actual[1:]==saved[1:]
    other.close()


def test_background_decode_and_stale_channel(app):
    import threading
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QTimer
    class SlowReader(SyntheticReader):
        def __init__(self):
            super().__init__(width=512,height=512)
            self.entered=threading.Event()
            self.release=threading.Event()
            self.worker_id=None
        def _read_region(self,region,channels):
            self.worker_id=threading.get_ident()
            self.entered.set()
            if not self.release.wait(5):
                raise RuntimeError("test gate timed out")
            return super()._read_region(region,channels)
    w=MainWindow()
    w.show()
    app.processEvents()
    reader=SlowReader()
    try:
        w.attach(reader,"slow synthetic")
        c=w.canvas
        c.load_next()
        assert reader.entered.wait(2)
        assert reader.worker_id!=threading.get_ident()
        ticks=[]
        QTimer.singleShot(0,lambda:ticks.append(1))
        QTest.qWait(20)
        assert ticks and c.busy
        c.set_channels([1])
        c.zoom_at(1.5,QPointF(100,80))
        assert len(c.pending)<=192
        reader.release.set()
        drain(c)
        for r in c.regions:
            assert c.cache.get((r,(0,))) is None
            a=c.cache.get((r,(1,)))
            assert a is not None
        assert c.cache.used_bytes<=64*1024**2
    finally:
        reader.release.set()
        w.close()
    assert reader._closed

def test_saiviewer_sync_controls_present(app):
    w=MainWindow()
    try:
        assert w.roi_panel.saiviewer_button.text()=="查看 / 手动刷新 SaiViewer ROI"
        assert w.roi_panel.saiviewer_write_button.text()=="立即同步 SaiViewer ROI"
        assert w._saiviewer_timer.interval()==1500
        assert hasattr(w,"refresh_saiviewer_history") and hasattr(w,"write_saiviewer_rois")
    finally:
        w.close()

def test_saiviewer_auto_import_and_write(app,tmp_path,monkeypatch):
    import hashlib,json
    from PySide6.QtCore import QSettings
    from bioslide.roi import ROI
    from bioslide import saiviewer
    slide=tmp_path/"auto.svs";slide.write_bytes(b"synthetic slide identity")
    folder=tmp_path/"SaiviewerSetting";folder.mkdir()
    image_id=hashlib.md5(slide.read_bytes()).hexdigest()
    setting={"filename":"auto","path":str(slide),"md5":image_id,"imageSize":{"x":300,"y":220}}
    (folder/f"{image_id}-setting.json").write_text(json.dumps(setting),encoding="utf-8")
    points=folder/f"{image_id}-tracePoints.json"
    points.write_text(json.dumps([{"type":"polygon","id":1,"Cname":"external",
        "points":[{"x":10,"y":20},{"x":40,"y":20},{"x":40,"y":60},{"x":10,"y":60}]}]),encoding="utf-8")
    settings=QSettings(str(tmp_path/"prefs.ini"),QSettings.Format.IniFormat)
    w=MainWindow(settings=settings)
    try:
        w.attach(SyntheticReader(width=300,height=220),str(slide),path_key=str(slide))
        assert w._saiviewer_timer.isActive()
        assert len(w.canvas.rois)==1 and w.canvas.rois[0].legacy_kind=="SaiViewer polygon"
        assert w.canvas.history_reviewed
        w.canvas.rois.append(ROI(150,110,24,18,label="automatic",uid="2"*32))
        monkeypatch.setattr(saiviewer,"ensure_closed",lambda:(_ for _ in ()).throw(RuntimeError("Close SaiViewer before syncing")))
        w.saiviewer_auto_sync_tick()
        assert len(json.loads(points.read_text(encoding="utf-8")))==1
        assert w._saiviewer_waiting
        monkeypatch.setattr(saiviewer,"ensure_closed",lambda:None)
        w.saiviewer_auto_sync_tick()
        saved=json.loads(points.read_text(encoding="utf-8"))
        assert len(saved)==2 and saved[-1]["Cname"]=="automatic"
        assert next(r for r in w.canvas.rois if r.label=="automatic").export_count==1
    finally:
        w.close()


@pytest.mark.skipif(not os.environ.get("BIOSLIDE_VSI") or not os.environ.get("BIOSLIDE_BF_JAR"),
                    reason="real VSI and Java fixture not configured")
def test_real_vsi_background_gui(app):
    from bioslide.bioformats_reader import BioFormatsReader
    path=os.environ["BIOSLIDE_VSI"]
    reader=BioFormatsReader(path,jar=os.environ["BIOSLIDE_BF_JAR"],series=0,z=0,t=0)
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.attach(reader,path)
        w.canvas.native_zoom()
        drain(w.canvas)
        assert w.canvas.cache.used_bytes>0
        assert not w.canvas.grab().isNull()
    finally:
        w.close()


def test_fluorescence_merge_panel(app):
    from bioslide.fluorescence import compose
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.attach(SyntheticReader(width=512,height=512),"synthetic multichannel")
        c=w.canvas
        panel=w.fluorescence_panel
        panel.set_color(0,(255,0,0))
        panel.set_color(1,(0,255,0))
        panel.mode.setChecked(True)
        drain(c)
        assert not w.channel_box.isEnabled()
        r=c.regions[0]
        # Access reader only after worker completed.
        raw=c.reader.read_region(r)
        expected=compose(iter(raw),panel.styles,r.height,r.width)
        np.testing.assert_array_equal(c.cache.get((r,c.channels)),expected)
        panel.solo(1)
        drain(c)
        a=c.cache.get((r,c.channels))
        assert not a[:,:,0].any() and not a[:,:,2].any()
        panel.rows[1][0].setChecked(False)
        drain(c)
        assert not c.cache.get((r,c.channels)).any()
        panel.mode.setChecked(False)
        drain(c)
        assert w.channel_box.isEnabled() and c.fluorescence is None
    finally:
        w.close()


def test_fluorescence_window_and_histogram(app):
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.attach(SyntheticReader(width=512,height=512),"sample")
        panel=w.fluorescence_panel
        panel.mode.setChecked(True)
        panel.low.setText("100")
        panel.high.setText("2000")
        panel.gamma.setText("1.5")
        panel.apply_window()
        assert panel.styles[0].low==100 and panel.styles[0].gamma==1.5
        panel.request_sample(True)
        drain(w.canvas)
        assert panel.histogram.data is not None
        assert panel.styles[0].low==panel.histogram.data["low"]
        assert panel.styles[0].high==panel.histogram.data["high"]
        assert panel.styles[0].gamma==1.5
        panel.reset_window()
        assert panel.styles[0].high==65535 and panel.styles[0].gamma==1
    finally:
        w.close()


def test_display_recipe_batch_and_switch(app,tmp_path):
    from bioslide.reader import SlideReader,SlideInfo,Level
    class Named(SyntheticReader):
        def __init__(self,names):
            super().__init__(width=128,height=128)
            self.info=SlideInfo(self.info.levels,tuple(names),"uint16")
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        a,b,c=[str(tmp_path/name) for name in ("a.tif","b.tif","c.tif")]
        w.file_paths={a,b,c}
        w.attach(Named(["DAPI","FITC"]),a,path_key=a)
        panel=w.fluorescence_panel
        panel.mode.setChecked(True)
        panel.set_window(0,100,1000,1.5)
        assert w.queue_batch()==2
        w.attach(Named(["FITC","DAPI"]),c,path_key=c)
        assert w.canvas.fluorescence is None
        w.attach(Named(["DAPI","FITC"]),b,path_key=b)
        assert w.canvas.fluorescence[0].high==1000
        assert w.canvas.fluorescence[0].gamma==1.5
        w.attach(Named(["DAPI","FITC"]),a,path_key=a)
        assert w.canvas.fluorescence[0].high==1000
        drain(w.canvas)
    finally:
        w.close()


def test_rgb_display_recipe_gui(app,tmp_path):
    path=tmp_path/"rgb.tif"
    a=np.full((64,64,3),120,dtype=np.uint8)
    tifffile.imwrite(path,a,photometric="rgb")
    # Force known RGB metadata via a procedural reader; TIFF metadata mapping
    # is tested independently by existing TIFF reader tests.
    from bioslide.reader import SlideReader,SlideInfo,Level
    class RGB(SlideReader):
        def __init__(self):
            super().__init__(SlideInfo((Level(64,64),),("Red","Green","Blue"),"uint8"))
        def _read_region(self,r,channels):
            return np.full((len(channels),r.height,r.width),120,dtype=np.uint8)
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.attach(RGB(),"synthetic RGB")
        p=w.brightfield_panel
        assert p.isEnabled()
        p.controls["brightness"].setValue(.1)
        p.mode.setChecked(True)
        drain(w.canvas)
        r=w.canvas.regions[0]
        assert (w.canvas.cache.get((r,(0,1,2)))==146).all()
        recipe=w.current_recipe()
        w.attach(RGB(),"second RGB")
        assert w.canvas.brightfield is None
        w.apply_recipe(recipe)
        drain(w.canvas)
        assert w.canvas.brightfield.brightness==.1
    finally:
        w.close()


def test_roi_gui_fixed_and_rotated(app):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from bioslide.roi import extract_native
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.demo()
        c=w.canvas
        p=w.roi_panel
        p.mode.setCurrentIndex(2)
        p.width_box.setValue(128)
        p.height_box.setValue(64)
        QTest.mouseClick(c,Qt.MouseButton.LeftButton,pos=c.rect().center())
        assert len(c.rois)==1
        r=c.rois[0]
        assert (r.width,r.height,r.angle)==(128,64,0)
        drain(c)
        raw=extract_native(c.reader,r,[1])
        assert raw.shape==(1,64,128) and raw.dtype==np.uint16
        c.set_angle(37)
        p.mode.setCurrentIndex(1)
        p.allow_once.setChecked(True)
        start=QPointF(c.width()/2-25,c.height()/2-20)
        end=QPointF(c.width()/2+25,c.height()/2+20)
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=start.toPoint())
        QTest.mouseMove(c,end.toPoint())
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=end.toPoint())
        assert len(c.rois)==2
        assert c.rois[1].angle==pytest.approx(-37)
        assert p.items.count()==2
        c.delete_roi(0)
        assert p.items.count()==1
        w.demo()
        assert not c.rois and p.items.count()==0
    finally:
        w.close()


def test_roi_state_per_file(app,tmp_path):
    from bioslide.roi import fixed_roi
    paths=[tmp_path/"a.tif",tmp_path/"b.tif"]
    for path in paths:
        tifffile.imwrite(path,np.zeros((100,120),dtype=np.uint16),tile=(16,16))
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.open_path(paths[0])
        c=w.canvas
        roi=fixed_roi(50,50,20,30,0,"pixels",c.reader.info)
        c.add_roi(roi)
        w.open_path(paths[1])
        assert not c.rois
        w.open_path(paths[0])
        assert c.rois==[roi]
    finally:
        w.close()


def test_roi_annotation_restart_and_overlap(app,tmp_path):
    from PySide6.QtCore import QSettings
    from bioslide.roi import fixed_roi
    settings=QSettings(str(tmp_path/"roi.ini"),QSettings.Format.IniFormat)
    path=tmp_path/"tissue.tif"
    tifffile.imwrite(path,np.zeros((200,200),dtype=np.uint16),tile=(16,16))
    w=MainWindow(settings=settings)
    w.show()
    app.processEvents()
    try:
        w.open_path(path)
        c=w.canvas
        w.roi_panel.new_group.setText("Control")
        roi=fixed_roi(60,60,40,40,0,"pixels",c.reader.info)
        c.add_roi(roi)
        c.edit_roi(0,"Control","CA1-01","mouse 1")
        c.mark_exported(c.rois[0].uid)
        uid=c.rois[0].uid
        with pytest.raises(ValueError,match="重叠"):
            c.add_roi(fixed_roi(65,60,40,40,0,"pixels",c.reader.info))
        assert len(c.rois)==1
    finally:
        w.close()
    other=MainWindow(settings=QSettings(str(tmp_path/"roi.ini"),QSettings.Format.IniFormat))
    other.show()
    app.processEvents()
    try:
        other.open_path(path)
        c=other.canvas
        assert len(c.rois)==1
        r=c.rois[0]
        assert (r.uid,r.group,r.label,r.note,r.export_count)==(uid,"Control","CA1-01","mouse 1",1)
        with pytest.raises(ValueError,match="重叠"):
            c.add_roi(fixed_roi(60,60,40,40,37,"pixels",c.reader.info))
        other.roi_panel.allow_once.setChecked(True)
        c.add_roi(fixed_roi(60,60,40,40,37,"pixels",c.reader.info))
        assert len(c.rois)==2 and not c.allow_overlap_once
        c.delete_roi(1)
        assert len(c.rois)==1
    finally:
        other.close()


def test_legacy_history_preview_and_gate(app,tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt,QSettings
    from bioslide.legacy_annotations import read_caseviewer,merge_reviewed
    from bioslide.roi import fixed_roi
    settings=QSettings(str(tmp_path/"history.ini"),QSettings.Format.IniFormat)
    path=tmp_path/"old.tif"
    tifffile.imwrite(path,np.zeros((200,200),dtype=np.uint16),tile=(16,16))
    xml=tmp_path/"old_Annotations.xml"
    xml.write_text('<root><destination><annotations><annotation name="旧区" type="Rectangle"><p x="80" y="80"/><p x="120" y="80"/><p x="120" y="120"/><p x="80" y="120"/></annotation></annotations></destination></root>',encoding="utf-8")
    w=MainWindow(settings=settings)
    w.show()
    app.processEvents()
    try:
        w.open_path(path)
        c=w.canvas
        assert not c.history_reviewed
        assert "old_Annotations.xml" in w.roi_panel.history_note.text()
        w.roi_panel.mode.setCurrentIndex(2)
        w.roi_panel.width_box.setValue(20)
        w.roi_panel.height_box.setValue(20)
        QTest.mouseClick(c,Qt.MouseButton.LeftButton,pos=c.rect().center())
        assert not c.rois
        rr,issues=read_caseviewer(xml,c.reader.info)
        assert not issues
        w.roi_panel.show_preview(rr)
        assert not c.rois and len(c.history_preview)==1
        c.rois=merge_reviewed(c.rois,rr,c.reader.info)
        w.cancel_history_preview()
        c.rois_changed.emit()
        with pytest.raises(ValueError,match="重叠"):
            c.add_roi(fixed_roi(100,100,10,10,0,"pixels",c.reader.info))
    finally:
        w.close()
    other=MainWindow(settings=settings)
    try:
        other.open_path(path)
        assert other.canvas.rois[0].legacy_name=="旧区"
    finally:
        other.close()


def test_embedded_mrxs_caseviewer_history_preview_and_import(app,tmp_path,monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QMessageBox
    from bioslide.roi import ROI
    path=tmp_path/'slide.mrxs';path.write_bytes(b'fixture')
    side=path.with_suffix('');side.mkdir()
    (side/'Slidedat.ini').write_text('[GENERAL]\nSLIDE_VERSION=01.03',encoding='ascii')
    (side/'Index.dat').write_bytes(b'index')
    caption='\u7528\u4e8e\u9020\u6a21'
    xml=(f'<data><object_privilege/><slide_flag_data><slide_flag ObjectGUID="{{E5503F9A-24A8-4095-AA8F-1677C81F27D7}}"/>'
         f'<SimpleBookmark Caption="{caption}" Desc=""/><polygon_data><polygon_points polypointcount="5">'
         '<polygon_point polypointX="50" polypointY="60"/><polygon_point polypointX="54" polypointY="60"/>'
         '<polygon_point polypointX="54" polypointY="65"/><polygon_point polypointX="50" polypointY="65"/>'
         '<polygon_point polypointX="50" polypointY="60"/></polygon_points></polygon_data></slide_flag_data></data>')
    (side/'Data0022.dat').write_bytes(xml.encode('utf-8'))
    monkeypatch.setattr(QMessageBox,'question',lambda *a,**k:QMessageBox.StandardButton.Yes)
    w=MainWindow(settings=QSettings(str(tmp_path/'prefs.ini'),QSettings.Format.IniFormat))
    try:
        w.attach(SyntheticReader(width=200,height=200),str(path),path_key=str(path.resolve()))
        assert not w.canvas.history_reviewed
        assert len(w.canvas.history_preview)==1
        assert w.canvas.history_preview[0].legacy_name==caption
        w.confirm_history_import()
        assert not w.canvas.history_preview and len(w.canvas.rois)==1
        assert w.canvas.rois[0].legacy_source and w.canvas.rois[0].legacy_points
        w.ack_history()
        assert w.canvas.history_reviewed
    finally:w.close()


def test_annotation_exchange_menu(app,tmp_path):
    from bioslide.annotation_exchange import export_geojson,read_geojson,export_portable,read_portable
    from bioslide.roi import fixed_roi
    path=tmp_path/"slide.tif"
    tifffile.imwrite(path,np.zeros((100,100),dtype=np.uint16),tile=(16,16))
    w=MainWindow()
    try:
        w.open_path(path)
        c=w.canvas
        c.add_roi(fixed_roi(50,50,20,20,15,"pixels",c.reader.info))
        c.edit_roi(0,"Control","肺泡","SFTPC")
        export_geojson(tmp_path/"slide.geojson",c.reader,c.rois)
        rr,issues=read_geojson(tmp_path/"slide.geojson",c.reader.info)
        assert not issues and rr[0].group=="Control"
        w.roi_panel.show_preview(rr)
        assert len(c.history_preview)==1
        w.cancel_history_preview()
        export_portable(tmp_path/"backup.json",str(path),c.reader,c.rois)
        rows,_=read_portable(tmp_path/"backup.json",str(path),c.reader)
        assert rows==c.rois
    finally:
        w.close()


def test_ssi_gui_worker(app):
    import threading
    w=MainWindow()
    try:
        main=threading.get_ident()
        assert w.ssi_task(threading.get_ident)!=main
        def fail():
            raise ValueError("mock error")
        with pytest.raises(ValueError,match="mock error"):
            w.ssi_task(fail)
        menu=next(m for m in w.menuBar().actions() if m.text()=="标注交换").menu()
        assert any("SSI 只读" in a.text() for a in menu.actions())
    finally:
        w.close()


def test_crop_relocation_preview_only(app,tmp_path):
    from bioslide.relocate import find_candidates
    from bioslide.reader import SlideReader,SlideInfo,Level
    from bioslide.legacy_annotations import merge_reviewed
    class R(SlideReader):
        def __init__(self):
            self.a=np.random.default_rng(3).integers(0,65535,(200,200),dtype=np.uint16)
            super().__init__(SlideInfo((Level(200,200),),("signal",),"uint16"))
        def _read_region(self,r,channels):
            return self.a[r.y:r.y+r.height,r.x:r.x+r.width][None].copy()
    w=MainWindow()
    try:
        reader=R()
        w.attach(reader,"synthetic crop")
        drain(w.canvas)
        q=reader.a[50:90,80:120].copy()
        rows=find_candidates(reader,q,0,40,40)
        w.relocation_pending=True
        w.roi_panel.show_preview([m.roi for m in rows])
        assert not w.canvas.rois and len(w.canvas.history_preview)>1
        assert rows[0].box==(80,50,120,90)
        w.canvas.rois=merge_reviewed([], [rows[0].roi],reader.info)
        w.cancel_history_preview()
        assert len(w.canvas.rois)==1 and not w.relocation_pending
    finally:
        w.close()


def test_project_multi_slide_restore(app,tmp_path):
    from PySide6.QtCore import QSettings
    from bioslide.roi import fixed_roi
    from bioslide.project_archive import save_project,load_project
    a,b=tmp_path/"a.tif",tmp_path/"b.tif"
    for p in (a,b):
        tifffile.imwrite(p,np.zeros((100,120),dtype=np.uint16),tile=(16,16))
    w=MainWindow(settings=QSettings(str(tmp_path/"one.ini"),QSettings.Format.IniFormat))
    w.show()
    try:
        w.add_paths([a,b])
        w.open_path(a)
        w.canvas.add_roi(fixed_roi(40,50,20,20,0,"pixels",w.canvas.reader.info))
        w.canvas.edit_roi(0,"Control","CA1","历史区域")
        w.fluorescence_panel.mode.setChecked(True)
        w.fluorescence_panel.set_window(0,10,1000,1.2)
        w.open_path(b)
        w.canvas.add_roi(fixed_roi(70,50,20,20,0,"pixels",w.canvas.reader.info))
        w.canvas.edit_roi(0,"Model","CA1","")
        f=tmp_path/"experiment.bioslide"
        save_project(f,w.project_entries())
    finally:
        w.close()
    other=MainWindow(settings=QSettings(str(tmp_path/"two.ini"),QSettings.Format.IniFormat))
    other.show()
    try:
        assert other.import_project_entries(load_project(f))==0
        other.open_path(a)
        assert other.canvas.rois[0].group=="Control"
        assert other.canvas.fluorescence[0].high==1000
        assert not other.canvas.history_reviewed
        other.open_path(b)
        assert other.canvas.rois[0].group=="Model"
        assert not other.project_pending
    finally:
        other.close()


def test_roi_metrics_and_batch_buttons(app):
    from bioslide.roi import fixed_roi
    from PySide6.QtWidgets import QPushButton
    w=MainWindow()
    try:
        w.demo()
        c=w.canvas
        c.add_roi(fixed_roi(100,100,100,50,0,"pixels",c.reader.info))
        assert "面积 312.500" in w.roi_panel.detail.text()
        assert "周长 75.000" in w.roi_panel.detail.text()
        names=[b.text() for b in w.roi_panel.findChildren(QPushButton)]
        assert any("批量导出" in n for n in names)
        assert any("周长CSV" in n for n in names)
    finally:
        w.close()


def test_dual_analysis_menu(app):
    w=MainWindow()
    try:
        menu=next(a.menu() for a in w.menuBar().actions() if a.text()=="科研定量")
        labels=[a.text() for a in menu.actions()]
        assert any("BioImage Quant Pro" in s for s in labels)
        assert any("BioImage Adaptive Lab" in s for s in labels)
        assert not any("自动" in s for s in labels)
    finally:
        w.close()


def test_project_result_receipts_restore(app,tmp_path):
    from PySide6.QtCore import QSettings
    from bioslide.roi_archive import source_signature
    from bioslide.project_archive import save_project,load_project
    path=tmp_path/"a.tif"
    tifffile.imwrite(path,np.zeros((100,100),dtype=np.uint16),tile=(16,16))
    w=MainWindow(settings=QSettings(str(tmp_path/"one.ini"),QSettings.Format.IniFormat))
    try:
        w.add_paths([path])
        w.open_path(path)
        sig=source_signature(path,w.canvas.reader)
        refs=[dict(handoff=str(tmp_path/"handoff"),result=str(tmp_path/"result"),engine="quant-pro",
                   handoff_sha256="a"*64,records_sha256="b"*64,source=sig)]
        w.save_result_receipts(refs)
        f=tmp_path/"study.bioslide"
        save_project(f,w.project_entries())
    finally:
        w.close()
    other=MainWindow(settings=QSettings(str(tmp_path/"two.ini"),QSettings.Format.IniFormat))
    try:
        assert other.import_project_entries(load_project(f))==0
        other.open_path(path)
        assert other.result_receipts()==refs
        assert other.project_entries()[0]["result_receipts"]==refs
    finally:
        other.close()


def test_free_measurement_gui_and_project(app,tmp_path):
    from PySide6.QtCore import QSettings,Qt,QPoint
    from PySide6.QtTest import QTest
    from bioslide.project_archive import save_project,load_project
    from bioslide.measurements import metrics
    path=tmp_path/"a.tif"
    tifffile.imwrite(path,np.zeros((100,100),dtype=np.uint16),tile=(16,16))
    w=MainWindow(settings=QSettings(str(tmp_path/"one.ini"),QSettings.Format.IniFormat))
    w.show()
    try:
        w.add_paths([path]);w.open_path(path);c=w.canvas
        c.set_angle(37);c.toggle_flip("x")
        w.choose_measurement_mode("measure-line")
        for point in (QPointF(30,30),QPointF(60,70)):
            c.add_measurement_point(c.image_at(c.screen_at(point)))
        assert metrics(c.measurements[0],c.reader.info)["length_px"]==pytest.approx(50)
        w.choose_measurement_mode("measure-polygon")
        for point in ((10,10),(20,10),(20,20),(10,20)):
            c.add_measurement_point(QPointF(*point))
        c.finish_measurement()
        assert len(c.measurements)==2
        c.add_measurement_point(QPointF(5,5))
        QTest.keyClick(c,Qt.Key.Key_Escape)
        assert not c.measure_points
        f=tmp_path/"study.bioslide";save_project(f,w.project_entries())
    finally:w.close()
    other=MainWindow(settings=QSettings(str(tmp_path/"two.ini"),QSettings.Format.IniFormat))
    try:
        other.import_project_entries(load_project(f));other.open_path(path)
        assert len(other.canvas.measurements)==2
        assert metrics(other.canvas.measurements[1],other.canvas.reader.info)["area_px2"]==100
    finally:other.close()


def test_project_recovery_snapshot(app,tmp_path):
    from PySide6.QtCore import QSettings
    from bioslide.project_recovery import Recovery
    w=MainWindow(settings=QSettings(str(tmp_path/"prefs.ini"),QSettings.Format.IniFormat))
    w.recovery=Recovery(tmp_path/"recovery")
    assert w.canvas.external_read is False
    try:
        path=tmp_path/"unopened.tif";path.write_bytes(b"fixture")
        w.add_paths([path])
        w.autosave_project()
        assert w.recovery.read()[0]["archive"] is None
        before=w.recovery.path.read_bytes()
        w.toggle_recovery(False)
        other=tmp_path/"other.tif";other.write_bytes(b"fixture")
        w.add_paths([other]);w.autosave_project()
        assert w.recovery.path.read_bytes()==before
        w.toggle_recovery(True)
        w.autosave_project()
        assert len(w.recovery.read())==2
    finally:w.close()


def test_preview_fast_path_exact_and_independent():
    # Exhaustively compare uint16 values against original float64 mapping.
    for dtype in (np.uint8,np.uint16):
        n=np.iinfo(dtype).max
        a=np.arange(n+1,dtype=dtype).reshape(1,1,-1)
        expected=np.rint(a.astype(np.float64)*255/n).astype(np.uint8)
        np.testing.assert_array_equal(preview_rgb(a)[0,:,0],expected[0,0])
    rgb=np.arange(3,dtype=np.uint8).reshape(3,1,1)
    out=preview_rgb(rgb);out[:]=255
    assert rgb.ravel().tolist()==[0,1,2]
    a=np.arange(100,dtype=">u2").reshape(1,10,10)*501
    np.testing.assert_array_equal(preview_rgb(a)[...,0],np.rint(a[0].astype(np.float64)*255/65535).astype(np.uint8))

def test_workspace_compact_and_quick_roi(app,tmp_path):
    from PySide6.QtCore import QSettings
    w=MainWindow(settings=QSettings(str(tmp_path/"prefs.ini"),QSettings.Format.IniFormat))
    w.show()
    try:
        w.demo();drain(w.canvas)
        w.compact_action.setChecked(True)
        assert all(d.isHidden() for d in w._work_docks)
        w.quick_roi_mode("free")
        assert not w.compact_action.isChecked()
        assert not w._roi_dock.isHidden() and w.canvas.roi_mode=="free"
        assert w.roi_scroll.widget() is w.roi_panel
        assert w.roi_scroll.widgetResizable()
        w.quick_roi_mode("pan")
        assert w.canvas.roi_mode=="pan"
        w.reset_workspace()
        assert not w._work_docks[0].isHidden()
        c=w.canvas
        epoch=c._epoch;c.set_channels(c.channels)
        assert c._epoch==epoch
        c.set_fluorescence(None);c.set_brightfield(None)
        assert c._epoch==epoch
    finally:w.close()


def test_cached_coarse_transition_and_epoch_isolation(app):
    from bioslide.viewer import SlideCanvas,read_preview
    c=SlideCanvas();c.resize(640,480)
    try:
        c.set_reader(SyntheticReader(width=2048,height=1536))
        c.center=QPointF(1024,768);c.zoom=.25;c.refresh();drain(c)
        assert c.level==1
        c.zoom=1.;c.refresh()
        assert c.level==0 and c.fallback_regions()
        assert all(r.level==1 for r in c.fallback_regions())
        assert not c.grab().isNull()
        drain(c)
        assert not c.fallback_regions()
        assert all(c.cache.peek((r,c.channels)) is not None for r in c.regions)
        # Change display epoch: all previous pixels (including fallback) disappear.
        c.set_channels((1,))
        assert not c.fallback_regions() and c.cache.used_bytes==0
        drain(c)
        for r in c.regions:
            np.testing.assert_array_equal(c.cache.peek((r,c.channels)),read_preview(c.reader,r,(1,)))
        c.set_reader(SyntheticReader(width=2048,height=1536))
        assert c.cache.used_bytes==0 and not c.fallback_regions()
    finally:c.shutdown()


def test_large_pyramid_navigation_stress(app):
    import time
    from bioslide.viewer import SlideCanvas,read_preview,MAX_VISIBLE
    from bioslide.reader import SlideReader,SlideInfo,Level
    from bioslide.fluorescence import default_styles
    from dataclasses import replace
    class Huge(SlideReader):
        def __init__(self,offset):
            self.offset=offset;self.reads=0;self.max_bytes=0
            levels=tuple(Level((100000+d-1)//d,(80000+d-1)//d,d,d) for d in (1,2,4,8,16,32,64,128,256))
            super().__init__(SlideInfo(levels,("A","B"),"uint16",.25,.25,"synthetic-stress"))
        def _read_region(self,region,channels):
            self.reads+=1
            d=int(self.info.levels[region.level].downsample_x)
            x=np.arange(region.x,region.x+region.width,dtype=np.uint64)*d
            y=np.arange(region.y,region.y+region.height,dtype=np.uint64)*d
            a=np.stack([((x[None,:]+3*y[:,None]+i*1009+self.offset)%65536).astype(np.uint16) for i in channels])
            self.max_bytes=max(self.max_bytes,a.nbytes)
            return a
    c=SlideCanvas();c.resize(800,600)
    first=Huge(0);second=Huge(19000)
    start=time.perf_counter();peak=0
    try:
        c.set_reader(first);drain(c)
        for i in range(64):
            c.center=QPointF(5000+(i*7919)%90000,5000+(i*3571)%70000)
            c.zoom=(.02,.05,.25,.5,1.,2.)[i%6]
            c.set_angle((i*17)%180)
            if i%8==0:c.toggle_flip("x")
            if i%7==0:c.set_channels(((i//7)%2,))
            if i%9==0:
                styles=default_styles(c.reader.info.channels,c.reader.info.dtype)
                c.set_fluorescence(tuple(replace(s,gamma=1.2) for s in styles))
            c.load_next()
            app.processEvents()
            peak=max(peak,c.cache.used_bytes)
            assert len(c.pending)<=MAX_VISIBLE and c.cache.used_bytes<=64*1024**2
        # Switch during an outstanding decode; old reader is closed only after it finishes.
        c.set_reader(second)
        assert first._closed and c.cache.used_bytes==0
        c.center=QPointF(50000,40000);c.zoom=1.;c.set_angle(37)
        drain(c)
        assert c.regions
        for r in c.regions:
            actual=c.cache.peek((r,c.channels))
            assert actual is not None
            np.testing.assert_array_equal(actual,read_preview(second,r,c.channels))
        peak=max(peak,c.cache.used_bytes)
        assert peak<=64*1024**2
        print("NAVIGATION_STRESS",{"logical_size":[100000,80000],"interactions":64,
              "reads":first.reads+second.reads,"peak_tile_cache_bytes":peak,
              "largest_native_region_bytes":max(first.max_bytes,second.max_bytes),
              "elapsed_s":round(time.perf_counter()-start,3)})
    finally:c.shutdown()
    assert second._closed and c.cache.used_bytes==0


def test_late_decoder_result_discarded(app):
    import threading
    from bioslide.viewer import SlideCanvas,read_preview
    entered=threading.Event();release=threading.Event()
    class Slow(SyntheticReader):
        def _read_region(self,region,channels):
            if channels==(0,) and not release.is_set():
                entered.set()
                if not release.wait(5):raise RuntimeError("fixture timed out")
            return super()._read_region(region,channels)
    c=SlideCanvas();c.resize(640,480)
    try:
        c.set_reader(Slow(width=1024,height=768))
        c.load_next();assert entered.wait(5)
        c.set_channels((1,))
        release.set();drain(c)
        assert c.regions
        for r in c.regions:
            assert c.cache.peek((r,(0,))) is None
            np.testing.assert_array_equal(c.cache.peek((r,(1,))),read_preview(c.reader,r,(1,)))
    finally:
        release.set();c.shutdown()


def test_external_roi_archive_change_not_overwritten(app,tmp_path):
    from PySide6.QtCore import QSettings
    from bioslide.roi import fixed_roi
    from bioslide.roi_archive import archive_key,encode_archive
    import json
    p=tmp_path/"source.tif"
    tifffile.imwrite(p,np.zeros((100,100),dtype=np.uint16),tile=(16,16))
    prefs=str(tmp_path/"prefs.ini")
    w=MainWindow(settings=QSettings(prefs,QSettings.Format.IniFormat))
    try:
        w.open_path(p)
        c=w.canvas
        r=fixed_roi(50,50,20,20,0,"pixels",c.reader.info)
        c.add_roi(r)
        key=archive_key(p,c.reader)
        other=QSettings(prefs,QSettings.Format.IniFormat)
        external=json.dumps(encode_archive(p,c.reader,[]),ensure_ascii=False)
        other.setValue(key,external);other.sync()
        w.save_roi_annotations()
        assert not w._roi_archive_valid
        other.sync()
        assert other.value(key)==external
    finally:w.close()


def test_modal_cancel_remains_responsive(app):
    import threading
    from PySide6.QtCore import QTimer
    from bioslide.modal_task import run_modal_task,TaskDialog
    from bioslide.roi_export import check_cancel,ExportCancelled
    cancel=threading.Event();release=threading.Event();observed=[]
    def work():
        if not release.wait(5):raise AssertionError("UI timer could not run")
        check_cancel(cancel)
    def request():
        dlg=app.activeModalWidget()
        observed.append(isinstance(dlg,TaskDialog))
        if isinstance(dlg,TaskDialog):
            dlg.reject()
            observed.append(cancel.is_set() and dlg.isVisible())
        QTimer.singleShot(100,release.set)
    QTimer.singleShot(100,request)
    with pytest.raises(ExportCancelled):
        run_modal_task(None,work,"fixture",cancel=cancel)
    assert observed==[True,True]

def test_modal_late_success_not_misreported(app):
    import threading
    from PySide6.QtCore import QTimer
    from bioslide.modal_task import run_modal_task,TaskDialog
    cancel=threading.Event();release=threading.Event()
    def work():
        if not release.wait(5):raise AssertionError("UI timer could not run")
        return "published"
    def request():
        dlg=app.activeModalWidget()
        if isinstance(dlg,TaskDialog):dlg.close()
        QTimer.singleShot(100,release.set)
    QTimer.singleShot(100,request)
    assert run_modal_task(None,work,"fixture",cancel=cancel)=="published"
    assert cancel.is_set()

def test_reader_operation_blocks_switch_and_close(app,tmp_path):
    from PySide6.QtCore import QSettings
    w=MainWindow(settings=QSettings(str(tmp_path/"prefs.ini"),QSettings.Format.IniFormat))
    w.show()
    try:
        w.demo();drain(w.canvas)
        c=w.canvas;original=c.reader;c.external_read=True
        w.demo()
        w.open_path(tmp_path/"absent.tif")
        assert c.reader is original
        assert not w.close()
        assert not original._closed
        c.external_read=False
        c.refresh();drain(c)
    finally:
        w.canvas.external_read=False;w.close()


def test_roi_panel_simplified_controls_and_group_isolation(app,tmp_path):
    from PySide6.QtCore import QSettings
    from bioslide.roi import fixed_roi
    w=MainWindow(settings=QSettings(str(tmp_path/"prefs.ini"),QSettings.Format.IniFormat))
    w.show()
    try:
        w.demo();c=w.canvas;p=w.roi_panel
        assert p.fixed_parameters.isHidden() and p.preview_controls.isHidden()
        p.mode.setCurrentIndex(p.mode.findData("pixels"))
        assert not p.fixed_parameters.isHidden() and p.width_box.suffix()==" px"
        p.mode.setCurrentIndex(p.mode.findData("micrometres"))
        assert p.width_box.suffix()==" μm"
        p.mode.setCurrentIndex(p.mode.findData("free"))
        assert p.fixed_parameters.isHidden()
        p.new_group.setText("Control")
        r=fixed_roi(300,300,100,100,0,"pixels",c.reader.info)
        c.add_roi(r)
        assert c.rois[0].group=="Control"
        assert p.group_pick.count()==2
        p.new_group.clear();p.group_pick.setCurrentIndex(1)
        assert c.next_group=="Control"
        assert "未导出 1" in p.roi_summary.text()
        c.mark_exported(c.rois[0].uid)
        assert "未导出 0" in p.roi_summary.text()
        from dataclasses import replace
        p.show_preview([replace(r,legacy_source="fixture")])
        assert not p.preview_controls.isHidden()
        p.show_preview([])
        assert p.preview_controls.isHidden()
        w.demo()
        assert p.new_group.text()=="" and c.next_group==""
        assert p.group_pick.count()==1
    finally:w.close()


def test_live_fluorescence_sliders_and_channel_switch(app):
    from PySide6.QtTest import QTest
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.attach(SyntheticReader(width=512,height=512),"synthetic slider exercise")
        p=w.fluorescence_panel
        p.mode.setChecked(True)
        events=[]
        p.changed.connect(events.append)
        for n in (120,140,180,220):
            p.window_sliders["gamma"].setValue(n)
        assert not events
        QTest.qWait(200)
        assert len(events)==1 and p.styles[0].gamma==pytest.approx(2.2)
        assert float(p.gamma.text())==pytest.approx(2.2)
        p.window_sliders["high"].setValue(2000)
        p.apply_slider_window()
        p.window_sliders["low"].setValue(9000)
        p.apply_slider_window()
        assert p.styles[0].low<p.styles[0].high
        p.gamma.setText("1.234")
        p.apply_window()
        assert p.styles[0].gamma==pytest.approx(1.234)
        p.window_sliders["gamma"].setValue(300)
        p.window_channel.setCurrentIndex(1)
        QTest.qWait(200)
        assert p.styles[0].gamma==pytest.approx(1.234)
        assert p.styles[1].gamma==pytest.approx(1.)
        p.reset_window()
        assert p.window_sliders["gamma"].value()==100
        drain(w.canvas)
    finally:
        w.close()


def test_brightfield_sliders_sync_restore_and_preview(app):
    from PySide6.QtTest import QTest
    from bioslide.viewer import BrightfieldPanel
    from bioslide.display_recipe import BrightfieldStyle
    p=BrightfieldPanel()
    p.setEnabled(True)
    p.mode.setChecked(True)
    events=[]
    p.changed.connect(events.append)
    for n in (20,30,40,50):
        p.sliders["brightness"].setValue(n)
    assert not events
    QTest.qWait(200)
    assert len(events)==1 and events[0].brightness==pytest.approx(.5)
    assert p.controls["brightness"].value()==pytest.approx(.5)
    p.controls["gamma"].setValue(1.73)
    assert p.sliders["gamma"].value()==173
    p.restore(BrightfieldStyle(),True)
    assert p.sliders["brightness"].value()==0
    assert p.sliders["gamma"].value()==100
    before=len(events)
    QTest.qWait(200)
    assert len(events)==before
    p.close()


def test_direct_view_controls_and_roi_presets(app):
    from PySide6.QtTest import QTest
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.demo()
        c=w.canvas
        w.rotation_slider.setValue(375)
        assert c.angle==pytest.approx(37.5)
        w.angle_box.setValue(-63.2)
        assert w.rotation_slider.value()==-632
        w.zoom_slider.setValue(-100)
        assert c.zoom*c.devicePixelRatioF()==pytest.approx(.1)
        c.native_zoom()
        assert w.zoom_slider.value()==0
        w.quick_roi_mode("pixels")
        p=w.roi_panel
        p.apply_size_preset(p.size_preset.findData(256))
        assert p.width_box.value()==256 and p.height_box.value()==256
        p.roi_angle_slider.setValue(225)
        assert c.roi_angle==pytest.approx(22.5)
        p.mode.setCurrentIndex(p.mode.findData("micrometres"))
        assert p.size_preset.findData(50)>0 and p.size_preset.findData(4096)<0
        w.resize(1366,768)
        QTest.qWait(100)
        assert not w.grab().isNull()
        drain(c)
    finally:
        w.close()


def test_fixed_roi_hover_is_non_mutating_and_modes_sync(app):
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        w.demo()
        w.quick_roi_mode("pixels")
        c=w.canvas
        p=w.roi_panel
        p.width_box.setValue(128)
        p.height_box.setValue(128)
        q=c.screen_at(QPointF(1000,1000))
        candidate=c.fixed_roi_preview(q)
        assert candidate is not None and candidate[1]
        assert not c.rois
        c.roi_hover=q
        assert not c.grab().isNull()
        c.add_roi(candidate[0])
        assert c.fixed_roi_preview(q)[1] is False
        c.history_reviewed=False
        assert c.fixed_roi_preview(c.screen_at(QPointF(2000,2000)))[1] is False
        assert w.quick_modes["pixels"].isChecked()
        w.quick_roi_mode("free")
        assert w.quick_modes["free"].isChecked()
        assert not w.quick_modes["pixels"].isChecked()
        assert c.roi_hover is None
        w.quick_modes["free"].trigger()
        assert w.quick_modes["free"].isChecked()
        w.resize(1366,768)
        QTest.qWait(100)
        assert w.width()<=1366 and w.height()<=768
        assert c.width()>=320 and c.height()>=240
    finally:
        w.close()


def test_mask_opacity_slider_live_and_cancel(app):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QSlider
    w=MainWindow()
    w.show()
    app.processEvents()
    try:
        original=w.result_opacity
        seen=[]
        def change():
            d=app.activeModalWidget()
            slider=d.findChild(QSlider)
            slider.setValue(73)
            seen.append(w.canvas.result_opacity)
            d.reject()
        QTimer.singleShot(100,change)
        w.set_result_opacity()
        assert seen==[.73]
        assert w.result_opacity==original
        assert w.canvas.result_opacity==original
    finally:
        w.close()


def test_compact_slide_rail_and_independent_panel_toggles(app,tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QSettings
    w=MainWindow(settings=QSettings(str(tmp_path/"rail.ini"),QSettings.Format.IniFormat))
    w.resize(1366,768)
    w.show()
    QTest.qWait(100)
    try:
        paths=[]
        for i in range(8):
            path=tmp_path/f"sample-{i}.tif"
            tifffile.imwrite(path,np.zeros((64,64),dtype=np.uint16),tile=(16,16))
            paths.append(path)
        w.add_paths(paths[:1])
        QTest.qWait(100)
        assert w.files.count()==1 and w.files.height()<=85
        assert w.navigator.height()<=240
        assert w.slide_filter.isHidden()
        w.add_paths(paths[1:])
        QTest.qWait(100)
        assert w.files.count()==8 and not w.slide_filter.isHidden()
        w.slide_filter.setText("sample-5")
        QTest.qWait(50)
        assert sum(not w.files.item(i).isHidden() for i in range(8))==1
        assert w.files.height()<=85
        w.slide_filter.clear()
        w.file_toggle.setChecked(True)
        assert w.files.isHidden() and not w.navigator.isHidden()
        w.file_toggle.setChecked(False)
        QTest.qWait(50)
        assert not w.files.isHidden()
        before=w.canvas.width()
        w.left_toggle.trigger()
        QTest.qWait(50)
        assert w._left_dock.isHidden() and w.canvas.width()>before
        w.left_toggle.trigger()
        QTest.qWait(50)
        assert not w._left_dock.isHidden()
        before=w.canvas.width()
        w.right_toggle.setChecked(False)
        QTest.qWait(50)
        assert all(d.isHidden() for d in w._work_docks[1:])
        assert w.canvas.width()>before
        w.right_toggle.setChecked(True)
        QTest.qWait(50)
        assert not w._fluorescence_dock.isHidden()
        w.reset_workspace()
        QTest.qWait(50)
        assert not w._left_dock.isHidden()
        w.open_path(paths[0])
        w.canvas.add_roi(fixed_roi_for_rail(w.canvas))
        assert "ROI 1" in w.current_slide_summary.text()
        assert "待导出 1" in w.current_slide_summary.text()
    finally:
        w.close()


def fixed_roi_for_rail(canvas):
    from bioslide.roi import fixed_roi
    return fixed_roi(32,32,16,16,0,"pixels",canvas.reader.info)


def test_move_roi_mouse_drag_and_safety(app,tmp_path):
    from PySide6.QtCore import QPointF, Qt, QSettings
    from PySide6.QtTest import QTest
    from bioslide.roi import fixed_roi, native_region
    from dataclasses import replace
    path=tmp_path/"move.tif"
    tifffile.imwrite(path,np.zeros((512,512),dtype=np.uint16),tile=(32,32))
    prefs=tmp_path/"move.ini"
    w=MainWindow(settings=QSettings(str(prefs),QSettings.Format.IniFormat))
    w.resize(1366,768)
    w.show()
    app.processEvents()
    try:
        w.open_path(path)
        c=w.canvas
        c.history_reviewed=True
        c.add_roi(fixed_roi(120,120,64,48,0,"pixels",c.reader.info))
        c.edit_roi(0,"Control","CA1","keep")
        original=c.rois[0]
        c.add_roi(fixed_roi(380,380,64,64,0,"pixels",c.reader.info))
        w.quick_roi_mode("move")
        c.fit()
        drain(c)
        pos=lambda x,y:c.screen_at(QPointF(x,y)).toPoint()
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=pos(120,120))
        QTest.mouseMove(c,pos(240,220))
        assert c.rois[0]==original
        assert c.move_candidate(QPointF(pos(240,220)))[1]
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=pos(240,220))
        moved=c.rois[0]
        assert moved.uid==original.uid
        assert (moved.width,moved.height,moved.angle,moved.group,moved.label,moved.note)==(64,48,0,"Control","CA1","keep")
        assert abs(moved.cx-240)<=2 and abs(moved.cy-220)<=2
        native_region(moved,c.reader.info)
        c.begin_roi_move(c.screen_at(QPointF(moved.cx,moved.cy)))
        c.finish_roi_move(c.screen_at(QPointF(380,380)))
        assert c.rois[0]==moved
        c.begin_roi_move(c.screen_at(QPointF(moved.cx,moved.cy)))
        c.finish_roi_move(c.screen_at(QPointF(1,1)))
        assert c.rois[0]==moved
        c.begin_roi_move(c.screen_at(QPointF(moved.cx,moved.cy)))
        QTest.keyClick(c,Qt.Key.Key_Escape)
        assert c._roi_move is None and c.rois[0]==moved
        c.mark_exported(moved.uid)
        c.begin_roi_move(c.screen_at(QPointF(moved.cx,moved.cy)))
        assert c._roi_move is None
        c.rois[1]=replace(c.rois[1],legacy_source="legacy.xml")
        c.begin_roi_move(c.screen_at(QPointF(380,380)))
        assert c._roi_move is None
        # Remove test-only legacy marker before closing.
        c.rois[1]=replace(c.rois[1],legacy_source="")
        c.rois_changed.emit()
        assert w._roi_archive_valid
    finally:
        w.close()
    other=MainWindow(settings=QSettings(str(prefs),QSettings.Format.IniFormat))
    other.show()
    app.processEvents()
    try:
        other.open_path(path)
        assert other.canvas.rois[0].uid==moved.uid
        assert other.canvas.rois[0].cx==moved.cx
        assert other.canvas.rois[0].export_count==1
    finally:
        other.close()


def test_direct_crop_drag_copy_nudge_and_undo(app,tmp_path):
    from PySide6.QtCore import QPointF, Qt, QSettings
    from PySide6.QtTest import QTest
    from bioslide.roi import fixed_roi
    path=tmp_path/"direct.tif"
    tifffile.imwrite(path,np.zeros((512,512),dtype=np.uint16),tile=(32,32))
    w=MainWindow(settings=QSettings(str(tmp_path/"direct.ini"),QSettings.Format.IniFormat))
    w.resize(1366,768);w.show();app.processEvents()
    try:
        w.open_path(path)
        c=w.canvas;c.history_reviewed=True
        w.quick_roi_mode("pixels")
        w.roi_panel.width_box.setValue(48)
        w.roi_panel.height_box.setValue(48)
        c.fit();drain(c)
        pos=lambda x,y:c.screen_at(QPointF(x,y)).toPoint()
        QTest.mouseClick(c,Qt.MouseButton.LeftButton,pos=pos(100,100))
        assert len(c.rois)==1
        original=c.rois[0]
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=pos(100,100))
        QTest.mouseMove(c,pos(200,200))
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=pos(200,200))
        moved=c.rois[0]
        assert len(c.rois)==1 and moved.uid==original.uid and moved.cx>190
        assert c.roi_mode=="pixels"
        QTest.keyClick(c,Qt.Key.Key_Right)
        assert c.rois[0].cx==moved.cx+1
        QTest.keyClick(c,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier)
        assert c.rois[0]==moved
        QTest.keyClick(c,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier)
        assert c.rois[0]==original
        QTest.keyClick(c,Qt.Key.Key_D,Qt.KeyboardModifier.ControlModifier)
        assert c._roi_copy is not None
        QTest.mouseClick(c,Qt.MouseButton.LeftButton,pos=pos(300,300))
        assert len(c.rois)==2 and c.rois[1].uid!=original.uid
        assert c.rois[1].width==original.width and c.rois[1].height==original.height
        assert c.rois[1].export_count==0
        c.mark_exported(original.uid)
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=pos(100,100))
        QTest.mouseMove(c,pos(150,150))
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=pos(150,150))
        assert len(c.rois)==2 and c.rois[0].cx==original.cx
    finally:
        w.close()


def test_roi_transform_handles_and_temporary_pan(app,tmp_path):
    from PySide6.QtCore import QPointF, Qt, QSettings
    from PySide6.QtTest import QTest
    from bioslide.roi import fixed_roi,native_region
    path=tmp_path/"transform.tif"
    tifffile.imwrite(path,np.zeros((512,512),dtype=np.uint16),tile=(32,32))
    w=MainWindow(settings=QSettings(str(tmp_path/"transform.ini"),QSettings.Format.IniFormat))
    w.resize(1366,768);w.show();app.processEvents()
    try:
        w.open_path(path)
        c=w.canvas;c.history_reviewed=True
        w.quick_roi_mode("pixels")
        c.add_roi(fixed_roi(200,200,80,60,0,"pixels",c.reader.info))
        original=c.rois[0]
        c.fit();drain(c)
        assert not c.transform_handles()
        w.roi_panel.transform_toggle.setChecked(True)
        c.setFocus()
        assert len(c.transform_handles())==9
        start=c.transform_handles()[(1,1)]
        end=c.screen_at(QPointF(280,260))
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=start.toPoint())
        QTest.mouseMove(c,end.toPoint())
        assert c.rois[0]==original
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=end.toPoint())
        resized=c.rois[0]
        assert resized.uid==original.uid and resized.width>110 and resized.height>80
        native_region(resized,c.reader.info)
        QTest.keyClick(c,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier)
        assert c.rois[0]==original
        handle=c.transform_handles()["rotate"]
        center=c.screen_at(QPointF(original.cx,original.cy))
        target=center+c.rotate(handle-center,35)
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=handle.toPoint())
        QTest.mouseMove(c,target.toPoint())
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=target.toPoint())
        assert abs(c.rois[0].angle-35)<3
        assert c.rois[0].width==80 and c.rois[0].height==60
        QTest.keyClick(c,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier)
        assert c.rois[0]==original
        previous=QPointF(c.center)
        start=c.screen_at(QPointF(200,200)).toPoint()
        end=c.screen_at(QPointF(240,230)).toPoint()
        QTest.keyPress(c,Qt.Key.Key_Space)
        QTest.mousePress(c,Qt.MouseButton.LeftButton,pos=start)
        QTest.mouseMove(c,end)
        QTest.mouseRelease(c,Qt.MouseButton.LeftButton,pos=end)
        QTest.keyRelease(c,Qt.Key.Key_Space)
        assert c.center!=previous and c.rois[0]==original
        assert c.roi_mode=="pixels" and not c._space_pan
        c.mark_exported(original.uid)
        assert not c.transform_handles()
    finally:
        w.close()


def test_roi_multiselect_and_protected_batch_actions(app,tmp_path):
    from PySide6.QtCore import QPointF, Qt, QSettings
    from PySide6.QtTest import QTest
    from bioslide.roi import fixed_roi
    path=tmp_path/"multi.tif"
    tifffile.imwrite(path,np.zeros((512,512),dtype=np.uint16),tile=(32,32))
    w=MainWindow(settings=QSettings(str(tmp_path/"multi.ini"),QSettings.Format.IniFormat))
    w.resize(1366,768);w.show();app.processEvents()
    try:
        w.open_path(path)
        c=w.canvas;c.history_reviewed=True
        w.quick_roi_mode("pixels")
        for i,xy in enumerate(((100,100),(250,250),(400,400))):
            c.add_roi(fixed_roi(*xy,40,40,0,"pixels",c.reader.info))
            c.edit_roi(i,"Control",f"R{i}","individual")
        c.fit();drain(c)
        QTest.mouseClick(c,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,pos=c.screen_at(QPointF(100,100)).toPoint())
        assert c.selected_indices()==[0,2]
        assert len(w.roi_panel.items.selectedItems())==2
        original=list(c.rois)
        assert c.batch_edit_rois(c.selected_indices(),group="Model")
        assert c.rois[0].group==c.rois[2].group=="Model" and c.rois[1]==original[1]
        assert c.rois[0].uid==original[0].uid and c.rois[0].label=="R0" and c.rois[0].note=="individual"
        c.mark_exported(c.rois[2].uid)
        before=list(c.rois)
        assert not c.batch_edit_rois([0,2],group="Blocked")
        assert not c.batch_delete_rois([0,2]) and c.rois==before
        w.roi_panel.select_unexported()
        assert c.selected_indices()==[0,1]
        assert c.batch_delete_rois(c.selected_indices())
        assert len(c.rois)==1 and c.rois[0]==before[2]
        assert not c.selected_indices()
    finally:
        w.close()


def test_histogram_mouse_drag_compare_and_lock(app):
    from PySide6.QtCore import QPoint,Qt
    from PySide6.QtTest import QTest
    from bioslide.viewer import FluorescencePanel
    p=FluorescencePanel()
    p.configure(("DAPI","FITC"),"uint16")
    p.resize(360,650);p.show();app.processEvents()
    try:
        p.mode.setChecked(True)
        p.receive_sample(0,{"level":0,"n":100,"low":100.,"high":40000.,"counts":[10,40,40,10],"edges":[0.,16000.,32000.,48000.,65535.]},"")
        h=p.histogram
        start=QPoint(round(h.x_at(0)),20)
        target=QPoint(round(h.x_at(12000)),20)
        QTest.mousePress(h,Qt.MouseButton.LeftButton,pos=start)
        QTest.mouseMove(h,target)
        QTest.mouseRelease(h,Qt.MouseButton.LeftButton,pos=target)
        assert 11000<p.styles[0].low<13000
        assert p.styles[0].high==65535
        assert "非采集饱和率" in p.clip_note.text()
        p.set_aliases(("DAPI","IBA1"))
        assert p.rows[1][0].text()=="IBA1" and p.window_channel.itemText(1)=="IBA1"
        assert p.names==("DAPI","FITC")
        adjusted=p.styles
        events=[]
        p.changed.connect(events.append)
        p.compare.setChecked(True)
        assert events[-1][0].low==0 and p.styles==adjusted
        assert not p.window_sliders["low"].isEnabled()
        p.compare.setChecked(False)
        assert events[-1]==adjusted
        p.lock.setChecked(True)
        assert not p.histogram.isEnabled() and not p.auto_button.isEnabled()
        p.histogram_changed("low",40000)
        assert p.styles==adjusted
        p.lock.setChecked(False)
        p.set_all_visible(False)
        assert not any(s.enabled for s in p.styles)
        p.set_all_visible(True)
        assert all(s.enabled for s in p.styles)
        p.reset_window()
        assert p.styles[0].low==0
    finally:
        p.close()


def test_fluorescence_batch_lock_compatible_and_compare_recipe(app,tmp_path):
    from PySide6.QtCore import QSettings
    w=MainWindow(settings=QSettings(str(tmp_path/"locks.ini"),QSettings.Format.IniFormat))
    w.show();app.processEvents()
    try:
        files=[]
        for name,dtype in (("A","uint16"),("B","uint16"),("C","uint8")):
            path=tmp_path/f"{name}.ome.tif"
            tifffile.imwrite(path,np.zeros((2,128,128),dtype=dtype),ome=True,photometric="minisblack",tile=(32,32),metadata={"axes":"CYX","Channel":{"Name":["DAPI","FITC"]}})
            files.append(path)
        w.add_paths(files)
        w.open_path(files[0])
        p=w.fluorescence_panel
        p.mode.setChecked(True)
        p.set_window(0,100,2000,1.5)
        record=w.current_recipe()
        p.compare.setChecked(True)
        assert w.current_recipe()==record
        p.compare.setChecked(False)
        assert w.queue_batch(lock=True)==2
        p.lock.setChecked(True)
        w.open_path(files[1])
        assert p.lock.isChecked() and w.current_recipe()==record
        w.open_path(files[2])
        assert not p.lock.isChecked()
        w.open_path(files[0])
        assert p.lock.isChecked() and w.current_recipe()==record
    finally:
        w.close()


def test_workspace_view_modes(app,tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtTest import QTest
    prefs=str(tmp_path/"workspace.ini")
    w=MainWindow(settings=QSettings(prefs,QSettings.Format.IniFormat))
    w.show();app.processEvents()
    try:
        w.demo();drain(w.canvas)
        nav=w.navigator
        w.floating_nav_action.setChecked(True)
        assert w._floating_nav is not None and w.navigator is nav
        w._floating_nav.reject();app.processEvents()
        assert w._floating_nav is None and not w.floating_nav_action.isChecked()
        assert w._nav_home.indexOf(nav)>=0
        w.fullscreen_action.setChecked(True);QTest.qWait(50)
        assert w.isFullScreen() and all(b.isHidden() for b in w._workspace_bars)
        w.fullscreen_action.setChecked(False);QTest.qWait(50)
        assert not w.isFullScreen() and not w._workspace_bars[0].isHidden()
        w.remember_layout_action.setChecked(True)
        w.slim_toolbar_action.setChecked(True)
        w.left_toggle.setChecked(False)
    finally:
        w.close()
    second=MainWindow(settings=QSettings(prefs,QSettings.Format.IniFormat))
    second.show();QTest.qWait(100)
    try:
        assert second.remember_layout_action.isChecked()
        assert second.slim_toolbar_action.isChecked()
        assert second._left_dock.isHidden()
        second.reset_workspace()
        assert not second._left_dock.isHidden()
    finally:
        second.close()


def test_pending_display_changes_settle_before_lock_and_switch(app,tmp_path):
    from PySide6.QtCore import QSettings
    prefs=QSettings(str(tmp_path/"pending.ini"),QSettings.Format.IniFormat)
    paths=[]
    for i in range(2):
        path=tmp_path/f"pending-{i}.ome.tif"
        tifffile.imwrite(path,np.full((2,128,128),1000+i*100,dtype=np.uint16),ome=True,
                         photometric="minisblack",tile=(32,32),
                         metadata={"axes":"CYX","Channel":{"Name":["DAPI","FITC"]}})
        paths.append(path)
    w=MainWindow(settings=prefs);w.show();app.processEvents()
    try:
        w.open_path(paths[0]);p=w.fluorescence_panel
        p.mode.setChecked(True)
        p.window_sliders["gamma"].setValue(170)
        assert p._preview_timer.isActive()
        p.lock.setChecked(True)
        assert p.styles[0].gamma==pytest.approx(1.7)
        assert w.canvas.fluorescence[0].gamma==pytest.approx(1.7)
        p.lock.setChecked(False)
        p.window_sliders["gamma"].setValue(220)
        p.compare.setChecked(True)
        assert p.styles[0].gamma==pytest.approx(2.2)
        assert w.canvas.fluorescence[0].gamma==1
        p.compare.setChecked(False)
        p.window_sliders["gamma"].setValue(260)
        w.canvas.history_reviewed=True
        assert w.export_preflight()
        assert w.canvas.fluorescence[0].gamma==pytest.approx(2.6)
        p.window_sliders["gamma"].setValue(310)
        w.open_path(paths[1])
        assert not p._preview_timer.isActive()
        assert w.canvas.fluorescence is None
        w.open_path(paths[0])
        assert w.canvas.fluorescence[0].gamma==pytest.approx(3.1)
        drain(w.canvas)
    finally:
        w.close()


def test_repeated_real_tiff_switch_archive_and_resource_release(app,tmp_path):
    """Repeated actual OME-TIFF opens; not a native-vendor or full RSS benchmark."""
    import hashlib,time
    from PySide6.QtCore import QSettings
    from bioslide.roi import fixed_roi
    from bioslide.viewer import MAX_VISIBLE
    from bioslide.roi_export import preview_display,export_bundle
    from PIL import Image
    paths=[]
    for i in range(6):
        path=tmp_path/f"animal-{i}.ome.tif"
        yy,xx=np.indices((256,320))
        planes=np.stack([xx+yy+i*5000,2*xx+yy+i*5000]).astype(np.uint16)
        tifffile.imwrite(path,planes,ome=True,photometric="minisblack",tile=(32,32),
                         metadata={"axes":"CYX","Channel":{"Name":["DAPI","FITC"]}})
        paths.append(path)
    hashes={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    settings=QSettings(str(tmp_path/"stress.ini"),QSettings.Format.IniFormat)
    w=MainWindow(settings=settings);w.resize(1366,768);w.show();app.processEvents()
    expected={};closed_count=0;peak=0;start=time.perf_counter()
    previous=None
    try:
        w.add_paths(paths)
        for iteration in range(24):
            i=iteration%len(paths);path=paths[i]
            w.open_path(path);c=w.canvas;p=w.fluorescence_panel
            if previous is not None:
                assert previous._closed
                closed_count+=1
            previous=c.reader
            assert c.reader is not None and not c.reader._closed
            if i not in expected:
                c.history_reviewed=True
                c.add_roi(fixed_roi(100+i*12,120,64,64,0,"pixels",c.reader.info))
                c.edit_roi(0,"Control" if i%2==0 else "Model",f"CA1-{i}","stress")
                p.mode.setChecked(True)
                p.set_window(0,0,15000,1.+i*.1)
                expected[i]=(c.rois[0],w.current_recipe())
            else:
                assert c.rois==[expected[i][0]]
                assert w.current_recipe()==expected[i][1]
            for n in range(4):
                c.set_angle((iteration*13+n*21)%180)
                c.zoom_at(1.05,QPointF(c.width()/2,c.height()/2))
                c.load_next()
                assert len(c.pending)<=MAX_VISIBLE
                peak=max(peak,c.cache.used_bytes)
                assert peak<=64*1024**2
            if iteration%6==0:drain(c)
        c=w.canvas
        drain(c)
        roi=c.rois[0]
        options=dict(styles=c.fluorescence,aliases=("DAPI","IBA1"),channels=c.channels)
        # Exclusively own decoder for preview/export, as the application does.
        c.external_read=True;c.timer.stop();c.wait_for_read()
        try:
            image,_=preview_display(c.reader,roi,"Merge",**options)
            dest=tmp_path/"stress-export"
            export_bundle(c.reader,roi,dest,**options)
            np.testing.assert_array_equal(np.asarray(image),np.asarray(Image.open(dest/"display_Merge.png")))
        finally:
            c.external_read=False;c.refresh()
    finally:
        w.close()
    assert previous._closed and w.canvas._executor is None
    assert w.canvas.cache.used_bytes==0 and not w.canvas.busy
    for p in paths:
        assert hashlib.sha256(p.read_bytes()).hexdigest()==hashes[p]
        # A lingering TIFF handle would commonly block rename on Windows.
        renamed=p.with_name(p.name+".check")
        p.rename(renamed);renamed.rename(p)
    print("REAL_TIFF_SWITCH_STRESS",{"slides":6,"opens":24,"closed_prior_readers":closed_count,
          "peak_tile_cache_bytes":peak,"source_hashes_unchanged":True,
          "elapsed_s":round(time.perf_counter()-start,3)})
