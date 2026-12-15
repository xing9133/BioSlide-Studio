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
(OUT/"capture-provenance.json").write_text(json.dumps({"commit":os.getenv("GITHUB_SHA","local"),"platform":platform.platform(),"qt_platform":app.platformName(),"screenshots":records,"data":"synthetic procedural TIFF (not tissue); optional CMU-1-Small-Region SVS CC0"},ensure_ascii=False,indent=2),encoding="utf-8")

# Use the existing reviewed manual as the textual basis. Insert only captured images.
import markdown
from weasyprint import HTML
from html import escape
src=(ROOT/"docs/USER-MANUAL-CN.md").read_text(encoding="utf-8")
src=src.replace("Stage 9.6｜","Stage 9.6.1｜")
src=src.replace("本手册的图为操作流程和界面结构示意，不是实际 Windows 截屏；真实厂商兼容性和物理电脑验收见末章。","本版附真实 BioSlide Studio Qt 界面截图，使用 GitHub Actions Linux 虚拟桌面运行。荧光截图为程序合成演示图，不是真实组织；公开 SVS 图如有附图则为 CC0 样本。不是物理 Windows 电脑验收。")
src=src.replace("本手册为源码对应的图文初版，尚待真实界面截屏和新手实机走查，不提供 EXE。","本手册附真实 Qt 界面截图，仍待普通 Windows 笔记本与新手实机走查，不提供 EXE。")
# Replace old text diagram; keep the explanatory flow in printable form.
src=re.sub(r"图 1：按当前 viewer.py 布局绘制的结构示意.*?"+r"\n"+chr(96)*3+r"text\n.*?\n"+chr(96)*3,"图 1：真实工作台截图见本章末。",src,flags=re.S)
flows=iter(["原始切片 → 原始位深 TIFF → 强度定量；原始切片 → 显示调色 → 展示图 → 论文组图。","核对历史 → 浏览组织 → 框选 ROI → 标注组别 → 检查 → 导出及保留清单。","核对 ROI → 手动选择 Quant Pro 或 Adaptive Lab → 独立参数及运行 → 结果与 Mask → BioSlide 读回核查。"])
src=re.sub(chr(96)*3+r"mermaid\n(.*?)\n"+chr(96)*3,lambda m:"\n\n**流程要点：** "+next(flows)+"\n\n",src,flags=re.S)
groups={
  1:[("01_start","首次启动界面")],
  2:[("25_compact_rail","紧凑左侧栏：单张切片的列表高度自适应"),("26_left_hidden","一键收起切片/导航栏，扩大中央画布"),("27_right_hidden","独立收起右侧参数区"),("02_preferences","快捷键与鼠标配置")],
  3:[("20_svs","真实公开 SVS 样本（CC0）：明场浏览")],
  4:[("21_rotation","拖动角度滑条后的视图旋转")],
  5:[("04_merge","真实多通道荧光工作台（合成演示数据）"),("05_single","单显 FITC 通道（合成演示数据）"),("06_color_menu","调色方案菜单"),("24_small_screen","1366×768 工作台：明场调色滑条")],
  6:[("03_history","真实历史状态确认窗口"),("15_history_menu","标注交换菜单：厂商迁移仍须验证")],
  7:[("07_roi","手动 ROI、实验组及固定尺寸参数（合成演示数据）"),("22_roi_hover","固定 ROI 光标跟随预览（未写入档案）"),("28_direct_drag","固定ROI模式：按住框内直接拖动"),("29_drag_placed","松开鼠标完成移动，保留尺寸及角度"),("08_export","高清 ROI 导出选项")],
  8:[("19_cross_slide","两张切片已独立选区后的批量导出窗口")],
  9:[("09_engine_config","独立工作站本机环境设置"),("10_quant","Quant Pro 定量交接窗口"),("11_adaptive","Adaptive Lab 定量交接窗口"),("14_analysis_menu","科研定量菜单"),("23_mask_opacity","Mask透明度实时滑条")],
  10:[("12_overview","全景、局部图及独立标尺设置"),("13_figure_menu","科研组图菜单")],
  11:[("16_project_menu","项目归档及恢复菜单"),("17_measure_menu","自由测量菜单")]
}
parts=re.split(r"(?m)(?=^## \d+\.)",src)
body=[]
for p in parts[1:]:
    chapter=int(re.match(r"## (\d+)\.",p).group(1))
    html=markdown.markdown(p,extensions=["tables","fenced_code"])
    body.append(f'<section id="chapter-{chapter}">'+html)
    for filename,caption in groups.get(chapter,[]):
        path=SHOTS/(filename+".png")
        if path.exists():
            body.append(f'<figure><img src="{path.as_uri()}"><figcaption>{escape(caption)} · 实际 Qt 截图</figcaption></figure>')
    body.append("</section>")
toc_items=[]
for p in parts[1:]:
    chapter,title=re.match(r"## (\d+)\. ([^\n]+)",p).groups()
    toc_items.append(f'<li><a href="#chapter-{chapter}">{escape(title)}</a></li>')
toc="".join(toc_items)
sha=os.getenv("GITHUB_SHA","local")[:12]
css="""
@page {size:A4; margin:17mm 17mm 18mm; @top-left {content:"BioSlide Studio  |  中文使用说明书";font-size:9pt;color:#64748b} @bottom-right {content:counter(page) " / " counter(pages);font-size:9pt;color:#64748b}}
@page :first {@top-left {content:none}}
html{font-family:"Noto Sans CJK SC",sans-serif;font-size:10.5pt;color:#1d2939;line-height:1.65}
h1,h2,h3{color:#163952;line-height:1.35;break-after:avoid} h2{font-size:20pt;border-bottom:2px solid #14877d;padding-bottom:3mm;margin-top:0} h3{font-size:14pt}
p{orphans:3;widows:3} a{color:#147c78;text-decoration:none} strong{color:#173d50}
section{break-before:page} figure{margin:5mm 0;break-inside:avoid;border:1px solid #d3dee4;padding:3mm;text-align:center} img{max-width:100%;max-height:145mm;width:auto;height:auto} figcaption{font-size:9pt;color:#526777;margin-top:2mm}
table{width:100%;border-collapse:collapse;font-size:9pt;margin:3mm 0;table-layout:fixed} td,th{border-bottom:1px solid #d8e1e7;padding:2mm;vertical-align:top;overflow-wrap:anywhere} th{background:#e6f2f2;color:#153f4d;text-align:left} tr{break-inside:avoid}
pre{background:#edf2f5;padding:3mm;font-size:8.5pt;white-space:pre-wrap;overflow-wrap:anywhere;break-inside:avoid} code{font-family:"Noto Sans Mono CJK SC",monospace;font-size:.9em;overflow-wrap:anywhere}
.cover{height:245mm;display:flex;flex-direction:column;justify-content:center;break-after:page} .kicker{letter-spacing:1px;color:#14877d;font-weight:bold} .cover h1{font-size:34pt;margin:3mm 0} .cover h2{font-size:23pt;border:none;color:#14877d} .meta{font-size:10pt;color:#526777;border-top:1px solid #bbcbd4;padding-top:5mm} .toc{break-after:page} .toc li{margin:2.2mm 0} .toc a::after{content:leader('.') target-counter(attr(href),page);color:#64748b}
"""
doc=f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>BioSlide Studio 中文使用说明书</title><style>{css}</style></head><body><div class="cover"><div class="kicker">RESEARCH IMAGING WORKSTATION · USER GUIDE</div><h1>BioSlide Studio</h1><h2>科研数字切片工作站<br>中文图文使用说明书</h2><p>从切片浏览、荧光调色、手动 ROI 到科研定量与组图</p><div class="meta">V0.8.4-dev0 · Stage 9.6.1<br>构建版本：{sha} · 真实 Qt 界面截取 {len(records)} 张<br>科研预览版，不用于临床诊断。<br>Linux 虚拟桌面截图；合成荧光演示非真实组织。<br>物理 Windows 和厂商兼容性仍待验收。</div></div><div class="toc"><h2>目录</h2><ol>{toc}</ol></div>{"".join(body)}</body></html>'
(OUT/"manual.html").write_text(doc,encoding="utf-8")
HTML(string=doc,base_url=str(OUT)).write_pdf(OUT/"BioSlide-Studio-User-Manual-CN.pdf")
print("Created PDF and",len(records),"real Qt captures")
