"""Stage 3 desktop preview. One tile per event-loop turn; no full-frame decode."""
from collections import deque
import math
import os
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QImage, QPainter
from PySide6.QtWidgets import (QApplication, QWidget, QMainWindow, QFileDialog,
    QInputDialog, QMessageBox, QLabel, QComboBox, QToolBar, QDockWidget)
from .cache import TileCache
from .reader import SyntheticReader
from .tiles import choose_level, visible_tiles
from .open_slide import open_slide, select_backend, BIOFORMATS, OPENSLIDE, TIFF

TILE=256
MAX_VISIBLE=192


def preview_rgb(pixels):
    """Fixed dtype range, no per-tile auto-contrast; display only."""
    dtype=pixels.dtype
    if dtype.kind in "ui":
        limits=np.iinfo(dtype)
        v=(pixels.astype(np.float64)-limits.min)/(float(limits.max)-limits.min)
    else:
        v=np.nan_to_num(pixels.astype(np.float64),nan=0.,posinf=1.,neginf=0.)
    rgb=np.rint(np.clip(v,0,1)*255).astype(np.uint8)
    if rgb.shape[0]==1:
        rgb=np.repeat(rgb,3,axis=0)
    if rgb.shape[0]!=3:
        raise ValueError("preview requires one or three channels")
    return np.ascontiguousarray(rgb.transpose(1,2,0))


class SlideCanvas(QWidget):
    changed=Signal()
    error=Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setMinimumSize(320,240)
        self.reader=None
        self.center=QPointF()
        self.zoom=1.0  # logical screen pixels per level-zero pixel
        self.channels=(0,)
        self.level=0
        self.cache=TileCache(max_bytes=64*1024**2,max_items=256)
        self.regions=()
        self.pending=deque()
        self.message=""
        self._drag=None
        self.timer=QTimer(self)
        self.timer.setInterval(1)
        self.timer.timeout.connect(self.load_next)

    def set_reader(self,reader):
        self.timer.stop()
        self.pending.clear()
        self.regions=()
        self.cache.clear()
        if self.reader is not None:
            self.reader.close()
        self.reader=reader
        self.channels=(0,)
        if reader is not None:
            names=tuple(x.lower() for x in reader.info.channels)
            if names[:3]==("red","green","blue"):
                self.channels=(0,1,2)
            self.fit()
        else:
            self.message=""
            self.update()
            self.changed.emit()

    def bounds(self):
        w=self.width()/self.zoom/2
        h=self.height()/self.zoom/2
        return self.center.x()-w,self.center.y()-h,self.center.x()+w,self.center.y()+h

    def image_at(self,p):
        return QPointF(self.center.x()+(p.x()-self.width()/2)/self.zoom,
                       self.center.y()+(p.y()-self.height()/2)/self.zoom)

    def screen_at(self,p):
        return QPointF((p.x()-self.center.x())*self.zoom+self.width()/2,
                       (p.y()-self.center.y())*self.zoom+self.height()/2)

    def fit(self):
        if self.reader is None:
            return
        lv=self.reader.info.levels[0]
        self.center=QPointF(lv.width/2,lv.height/2)
        self.zoom=min(self.width()/lv.width,self.height()/lv.height)*.95
        self.refresh()

    def native_zoom(self):
        if self.reader is not None:
            # 1 source pixel per physical display pixel (DPI-aware).
            self.zoom=1.0/self.devicePixelRatioF()
            self.refresh()

    def zoom_at(self,factor,p):
        if self.reader is None or not math.isfinite(factor) or factor<=0:
            return
        anchor=self.image_at(p)
        self.zoom=min(32.,max(1e-9,self.zoom*factor))
        self.center=QPointF(anchor.x()-(p.x()-self.width()/2)/self.zoom,
                           anchor.y()-(p.y()-self.height()/2)/self.zoom)
        self.refresh()

    def set_channels(self,channels):
        if self.reader is None:
            return
        channels=tuple(channels)
        if len(channels) not in (1,3) or len(set(channels))!=len(channels) or any(
                not 0<=c<len(self.reader.info.channels) for c in channels):
            raise ValueError("invalid preview channel selection")
        self.channels=channels
        self.cache.clear()
        self.refresh()

    def refresh(self):
        self.timer.stop()
        self.pending.clear()
        self.regions=()
        self.message=""
        if self.reader is None:
            self.update()
            return
        self.level=choose_level(self.reader.info,1/self.zoom)
        try:
            self.regions=visible_tiles(self.reader.info,self.level,self.bounds(),
                                       TILE,max_tiles=MAX_VISIBLE)
        except ValueError:
            self.message="当前视野超过瓦片预算；请放大浏览。"
        self.pending.extend(r for r in self.regions if self.cache.get((r,self.channels)) is None)
        if self.pending:
            self.timer.start()
        self.update()
        self.changed.emit()

    def load_next(self):
        if not self.pending or self.reader is None:
            self.timer.stop()
            return
        region=self.pending.popleft()
        try:
            rgb=preview_rgb(self.reader.read_region(region,self.channels))
            self.cache.put((region,self.channels),rgb)
        except Exception as exc:
            self.timer.stop()
            self.pending.clear()
            self.message=f"瓦片读取失败：{exc}"
            self.error.emit(self.message)
        if not self.pending:
            self.timer.stop()
        self.update()
        self.changed.emit()

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.fillRect(self.rect(),QColor("#121820"))
            if self.reader is None:
                p.setPen(QColor("#bac7d5"))
                p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"打开切片，或启动合成数据演示")
                return
            lv=self.reader.info.levels[self.level]
            for r in self.regions:
                a=self.cache.get((r,self.channels))
                if a is None:
                    continue
                image=QImage(a.data,r.width,r.height,a.strides[0],QImage.Format.Format_RGB888)
                origin=self.screen_at(QPointF(r.x*lv.downsample_x,r.y*lv.downsample_y))
                dst=QRectF(origin.x(),origin.y(),r.width*lv.downsample_x*self.zoom,
                           r.height*lv.downsample_y*self.zoom)
                p.drawImage(dst,image)
            if self.message:
                p.setPen(QColor("#f5ce8c"))
                p.drawText(self.rect().adjusted(12,12,-12,-12),
                           Qt.AlignmentFlag.AlignTop|Qt.TextFlag.TextWordWrap,self.message)
        finally:
            p.end()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.refresh()

    def wheelEvent(self,event):
        self.zoom_at(1.25**(event.angleDelta().y()/120),event.position())
        event.accept()

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._drag=event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self,event):
        if self._drag is not None:
            delta=event.position()-self._drag
            self._drag=event.position()
            self.center-=delta/self.zoom
            self.refresh()

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._drag=None
            self.unsetCursor()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("BioSlide Studio · 研究预览")
        self.resize(1100,720)
        self.canvas=SlideCanvas()
        self.setCentralWidget(self.canvas)
        self.jar=os.environ.get("BIOSLIDE_BF_JAR")
        self.source=""
        bar=QToolBar("切片浏览")
        bar.setMovable(False)
        self.addToolBar(bar)
        for title,callback in (("打开",self.open_dialog),("合成演示",self.demo),
                ("适应窗口",self.canvas.fit),("100% 像素",self.canvas.native_zoom),
                ("放大",lambda:self.zoom_center(1.25)),("缩小",lambda:self.zoom_center(.8))):
            action=QAction(title,self)
            action.triggered.connect(callback)
            bar.addAction(action)
        self.channel_box=QComboBox()
        self.channel_box.setMinimumWidth(145)
        self.channel_box.currentIndexChanged.connect(self.channel_changed)
        bar.addWidget(self.channel_box)
        self.details=QLabel("尚未打开图像")
        self.details.setWordWrap(True)
        self.details.setMargin(12)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        dock=QDockWidget("切片信息",self)
        dock.setWidget(self.details)
        dock.setMinimumWidth(200)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,dock)
        self.canvas.changed.connect(self.update_status)
        self.canvas.error.connect(lambda msg:self.statusBar().showMessage(msg))
        self.statusBar().showMessage("CPU 浏览原型 · 原始文件只读")
        self.setAcceptDrops(True)

    def zoom_center(self,factor):
        self.canvas.zoom_at(factor,QPointF(self.canvas.width()/2,self.canvas.height()/2))

    def attach(self,reader,source):
        self.source=str(source)
        self.canvas.set_reader(reader)
        self.channel_box.blockSignals(True)
        self.channel_box.clear()
        if len(reader.info.channels)>=3:
            self.channel_box.addItem("RGB（前3通道）",(0,1,2))
        for i,name in enumerate(reader.info.channels):
            self.channel_box.addItem(f"{name}（灰度）",(i,))
        self.channel_box.setCurrentIndex(self.channel_box.findData(self.canvas.channels))
        # Some Qt versions round-trip tuple user data as lists.
        for i in range(self.channel_box.count()):
            if tuple(self.channel_box.itemData(i))==self.canvas.channels:
                self.channel_box.setCurrentIndex(i)
                break
        self.channel_box.blockSignals(False)
        self.update_status()

    def demo(self):
        self.attach(SyntheticReader(width=4096,height=3072),"合成数据（非真实组织）")

    def channel_changed(self,index):
        if index>=0 and self.canvas.reader is not None:
            self.canvas.set_channels(self.channel_box.itemData(index))

    def update_status(self):
        r=self.canvas.reader
        if r is None:
            return
        i=r.info
        lv=i.levels[0]
        self.details.setText(f"{Path(self.source).name}\n\n格式：{i.source_format}\n"
            f"原始尺寸：{lv.width:,} × {lv.height:,}\n层级：{len(i.levels)}\n"
            f"数据类型：{i.dtype}\n通道：{', '.join(i.channels)}\n"
            f"X μm/px：{i.pixel_size_x_um if i.pixel_size_x_um is not None else '未知'}\n"
            f"Y μm/px：{i.pixel_size_y_um if i.pixel_size_y_um is not None else '未知'}\n\n"
            "当前为8-bit显示预览，不作为荧光定量数据。")
        if not self.canvas.message:
            self.statusBar().showMessage(f"显示 {self.canvas.zoom*self.canvas.devicePixelRatioF()*100:.1f}%"
                f"  |  Level {self.canvas.level}  |  待加载 {len(self.canvas.pending)}"
                f"  |  缓存 {self.canvas.cache.used_bytes/1024**2:.1f} MiB")

    def open_dialog(self):
        suffixes=" ".join("*"+x for x in sorted(BIOFORMATS|OPENSLIDE|TIFF))
        path,_=QFileDialog.getOpenFileName(self,"打开扫描切片","",f"扫描切片 ({suffixes});;全部文件 (*)")
        if path:
            self.open_path(path)

    def open_path(self,path):
        try:
            backend=select_backend(path)
            kwargs={}
            if backend=="bioformats":
                if not self.jar:
                    jar,_=QFileDialog.getOpenFileName(self,"选择 Bio-Formats JAR","","JAR (*.jar)")
                    if not jar:
                        return
                    self.jar=jar
                from .bioformats_reader import list_series
                rows=list_series(path,jar=self.jar)
                if not rows:
                    raise ValueError("没有可用场景")
                labels=[f"{x['series']+1}: {x['name']} | {x['width']}×{x['height']} | C{x['size_c']} Z{x['size_z']} T{x['size_t']}" for x in rows]
                choice,ok=QInputDialog.getItem(self,"选择场景","Series",labels,0,False)
                if not ok:
                    return
                row=rows[labels.index(choice)]
                kwargs=dict(jar=self.jar,series=row["series"],z=0,t=0)
                for axis in ("z","t"):
                    count=row["size_"+axis]
                    if count>1:
                        value,ok=QInputDialog.getInt(self,"选择层面",axis.upper()+"（从0开始）",0,0,count-1)
                        if not ok:
                            return
                        kwargs[axis]=value
            elif backend=="tiled-tiff":
                import tifffile
                with tifffile.TiffFile(path) as tif:
                    count=len(tif.series)
                if count>1:
                    value,ok=QInputDialog.getInt(self,"选择场景","Series（从0开始）",0,0,count-1)
                    if not ok:
                        return
                    kwargs["series"]=value
            self.attach(open_slide(path,backend=backend,**kwargs),path)
        except Exception as exc:
            QMessageBox.warning(self,"无法打开切片",str(exc))

    def dragEnterEvent(self,event):
        urls=event.mimeData().urls()
        if len(urls)==1 and urls[0].isLocalFile() and Path(urls[0].toLocalFile()).is_file():
            event.acceptProposedAction()

    def dropEvent(self,event):
        urls=event.mimeData().urls()
        if len(urls)==1 and urls[0].isLocalFile():
            self.open_path(urls[0].toLocalFile())
            event.acceptProposedAction()

    def closeEvent(self,event):
        self.canvas.set_reader(None)
        super().closeEvent(event)


def main():
    app=QApplication(sys.argv)
    app.setStyle("Fusion")
    window=MainWindow()
    window.show()
    if len(sys.argv)>1:
        QTimer.singleShot(0,lambda:window.open_path(sys.argv[1]))
    sys.exit(app.exec())


if __name__=="__main__":
    main()
