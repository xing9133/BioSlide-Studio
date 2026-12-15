"""Build a Chinese manual from real Qt widget captures; no clinical data."""
from pathlib import Path
import os, sys, time, re, hashlib, json, platform
import numpy as np
import tifffile
from PySide6.QtCore import QSettings, QTimer, Qt, QPointF
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QComboBox, QListWidget
from PySide6.QtTest import QTest
from PySide6.QtGui import QFont
from bioslide.viewer import MainWindow
from bioslide.roi import fixed_roi

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"manual-output"
SHOTS=OUT/"screenshots"
SHOTS.mkdir(parents=True,exist_ok=True)
app=QApplication([])
app.setStyle("Fusion")
app.setFont(QFont("Noto Sans CJK SC",10))
w=MainWindow(settings=QSettings(str(OUT/"demo-settings.ini"),QSettings.Format.IniFormat))
w.resize(1440,900)
w.show()
QTest.qWait(200)
records=[]
def drain():
    c=w.canvas
    deadline=time.monotonic()+30
    while c.busy and time.monotonic()<deadline:
        c.load_next()
        QTest.qWait(10)
    assert not c.busy and not c.message, c.message
    QTest.qWait(120)
def grab(widget,name):
    app.processEvents()
    QTest.qWait(120)
    im=widget.grab()
    assert not im.isNull()
    path=SHOTS/(name+".png")
    assert im.save(str(path))
    records.append({"file":path.name,"width":im.width(),"height":im.height(),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"title":widget.windowTitle()})
def modal(fn,name,expected,prepare=None,accept=False):
    errors=[]
    def snap():
        d=app.activeModalWidget()
        try:
            assert d is not None, "no active modal"
            assert expected in d.windowTitle(), d.windowTitle()
            if prepare:prepare(d)
            grab(d,name)
        except BaseException as e:errors.append(str(e))
        finally:
            if d is not None:
                if accept and isinstance(d,QMessageBox):
                    d.button(QMessageBox.StandardButton.Yes).click()
                else:d.reject()
    QTimer.singleShot(250,snap)
    fn()
    assert not errors, errors
def menu(name,file):
    a=next(a for a in w.menuBar().actions() if a.text()==name)
    m=a.menu()
    m.popup(w.menuBar().mapToGlobal(w.menuBar().actionGeometry(a).bottomLeft()))
    grab(m,file)
    m.close()
def synthetic_file(path,seed):
    # Procedural dots and rings for UI demonstrations only, not biological specimens.
    rng=np.random.default_rng(seed)
    h,k=720,1000
    yy,xx=np.ogrid[:h,:k]
    a=np.zeros((3,h,k),np.float32)
    for i in range(170):
        x=rng.integers(20,k-20);y=rng.integers(20,h-20)
        rad=rng.uniform(3,9)
        d=(xx-x)**2+(yy-y)**2
        a[0]+=rng.uniform(25000,58000)*np.exp(-d/(2*rad**2))
        if i%3!=0:a[1]+=rng.uniform(12000,40000)*np.exp(-d/(2*(rad*2.2)**2))
        if i%4==0:a[2]+=rng.uniform(12000,50000)*np.exp(-d/(2*(rad*.7)**2))
    a+=rng.integers(0,500,size=a.shape)
    tifffile.imwrite(path,np.clip(a,0,65535).astype(np.uint16),ome=True,photometric="minisblack",tile=(128,128),metadata={"axes":"CYX","Channel":{"Name":["DAPI","FITC","Cy3"]},"PhysicalSizeX":0.5,"PhysicalSizeXUnit":"µm","PhysicalSizeY":0.5,"PhysicalSizeYUnit":"µm"})
def set_roi(x,y,label):
    c=w.canvas
    c.add_roi(fixed_roi(x,y,150,120,0,"pixels",c.reader.info))
    c.edit_roi(len(c.rois)-1,"Demo",label,"Synthetic UI exercise")
    c.selected_roi=len(c.rois)-1
    c.rois_changed.emit()
def choose_history():
    modal(w.ack_history,"03_history","确认历史状态",accept=True)
def choose_all(d):
    for listwidget in d.findChildren(QListWidget):
        for i in range(listwidget.count()):
            it=listwidget.item(i)
            if it.flags() & Qt.ItemFlag.ItemIsUserCheckable:it.setCheckState(Qt.CheckState.Checked)
def choose_native(d):
    choose_all(d)
    for b in d.findChildren(QComboBox):
        idx=b.findData("native-yx")
        if idx>=0:b.setCurrentIndex(idx)
try:
    grab(w,"01_start")
    modal(w.edit_preferences,"02_preferences","快捷键与鼠标设置")
    sample=OUT/"synthetic-demo-A.ome.tif"
    sample2=OUT/"synthetic-demo-B.ome.tif"
    synthetic_file(sample,17);synthetic_file(sample2,23)
    w.open_path(sample)
    assert w.active_path and Path(w.active_path)==sample.resolve(), "failed opening demo TIFF"
    drain()
    w.show_color_panel()
    p=w.fluorescence_panel
    p.mode.setChecked(True)
    p.set_color(0,(70,100,255));p.set_color(1,(0,255,0));p.set_color(2,(255,0,0))
    drain()
    grab(w,"04_merge")
    p.request_sample(False);drain()
    assert p.histogram.data is not None
    grab(p.histogram,"33_histogram")
    p.compare.setChecked(True);drain();grab(w,"34_default_compare")
    p.compare.setChecked(False);drain()
    p.lock.setChecked(True);grab(w,"35_color_lock")
    p.lock.setChecked(False)
    w.rotation_slider.setValue(250);drain();grab(w,"21_rotation")
    w.rotation_slider.setValue(0);drain()
    p.solo(1);drain();grab(w,"05_single")
    for row in p.rows:row[0].setChecked(True)
    drain()
    menu("调色方案","06_color_menu")
    w.quick_roi_mode("pixels")
    choose_history()
    w.roi_panel.width_box.setValue(150);w.roi_panel.height_box.setValue(120)
    set_roi(330,250,"Field-A1");set_roi(650,440,"Field-A2")
    drain()
    grab(w,"07_roi")
    # Real mouse drag in fixed-size mode; no slider or tool change.
    original=w.canvas.rois[0]
    start=w.canvas.screen_at(QPointF(original.cx,original.cy)).toPoint()
    end=w.canvas.screen_at(QPointF(330,440)).toPoint()
    QTest.mousePress(w.canvas,Qt.MouseButton.LeftButton,pos=start)
    QTest.mouseMove(w.canvas,end)
    grab(w,"28_direct_drag")
    QTest.mouseRelease(w.canvas,Qt.MouseButton.LeftButton,pos=end)
    assert len(w.canvas.rois)==2 and w.canvas.rois[0].uid==original.uid
    assert w.canvas.rois[0].cy!=original.cy
    grab(w,"29_drag_placed")
    w.canvas.undo_roi_move()
    assert w.canvas.rois[0]==original
    w.canvas.selected_roi=1
    w.canvas.roi_selected.emit(1)
    w.roi_panel.transform_toggle.setChecked(True)
    grab(w,"30_roi_handles")
    w.roi_panel.transform_toggle.setChecked(False)
    QTest.mouseClick(w.canvas,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,
                     pos=w.canvas.screen_at(QPointF(original.cx,original.cy)).toPoint())
    assert len(w.canvas.selected_indices())==2
    grab(w,"31_roi_multiselect")
    modal(w.roi_panel.batch_edit_selected,"32_batch_annotation","批量标注")
    w.canvas.roi_selected.emit(1)
    w.resize(1366,768);QTest.qWait(150);drain()
    grab(w,"25_compact_rail")
    w.left_toggle.trigger();QTest.qWait(100);drain()
    grab(w,"26_left_hidden")
    w.left_toggle.trigger();QTest.qWait(100);drain()
    w.right_toggle.setChecked(False);QTest.qWait(100);drain()
    grab(w,"27_right_hidden")
    w.right_toggle.setChecked(True);QTest.qWait(100);drain()
    w.quick_roi_mode("pixels")
    w.resize(1440,900);QTest.qWait(100);drain()
    w.canvas.roi_hover=w.canvas.screen_at(QPointF(470,180))
    grab(w,"22_roi_hover")
    w.canvas.roi_hover=None
    modal(w.export_roi,"08_export","高清ROI导出")
    modal(w.configure_analysis_engines,"09_engine_config","独立定量工作站")
    modal(w.set_result_opacity,"23_mask_opacity","Mask显示透明度")
    modal(lambda:w.analysis_handoff("quant-pro"),"10_quant","定量交接",choose_native)
    modal(lambda:w.analysis_handoff("adaptive-lab"),"11_adaptive","定量交接",choose_native)
    modal(w.export_overview_figure,"12_overview","全景及局部图",choose_all)
    menu("科研组图","13_figure_menu")
    menu("科研定量","14_analysis_menu")
    menu("标注交换","15_history_menu")
    menu("科研项目","16_project_menu")
    menu("测量","17_measure_menu")
    w.open_path(sample2);drain()
    # A separate explicit review of this synthetic slide, using the real confirmation dialog.
    modal(w.ack_history,"18_second_history","确认历史状态",accept=True)
    set_roi(470,360,"Field-B1")
    modal(w.export_multiple_slides,"19_cross_slide","跨切片导出",choose_all)
    svs=ROOT/"test-data/svs/CMU-1-Small-Region.svs"
    if svs.exists():
        w.open_path(svs);drain()
        w.show_color_panel()
        grab(w,"20_svs")
        w.resize(1366,768);QTest.qWait(100);drain()
        w.brightfield_panel.mode.setChecked(True);drain()
        grab(w,"24_small_screen")
finally:
    w.close()
    app.processEvents()
(OUT/"capture-provenance.json").write_text(json.dumps({"commit":os.getenv("GITHUB_SHA","local"),"platform":platform.platform(),"qt_platform":app.platformName(),"screenshots":records,"data":"synthetic procedural TIFF (not tissue); optional CMU-1-Small-Region SVS CC0"},ensure_ascii=False,indent=2),encoding="utf-8")

# Flush native Qt objects before launching a fresh, Qt-free PDF renderer.
from PySide6.QtCore import QCoreApplication, QEvent
w.deleteLater()
QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
app.processEvents()
print("Captured",len(records),"real Qt screenshots",flush=True)
