"""Stage 3 desktop preview with bounded serial background decoding."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import math
import os
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal, QSettings, QStringListModel, QSize
from PySide6.QtGui import QAction, QColor, QImage, QPainter, QPolygonF, QPen, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QWidget, QMainWindow, QFileDialog,
    QInputDialog, QMessageBox, QLabel, QComboBox, QToolBar, QDockWidget, QListWidget, QListWidgetItem, QDoubleSpinBox, QLineEdit, QDialog, QDialogButtonBox, QFormLayout, QKeySequenceEdit, QCheckBox, QScrollArea, QVBoxLayout, QHBoxLayout, QPushButton, QColorDialog, QCompleter, QSlider, QStyle, QSplitter, QSizePolicy)
from .cache import TileCache
from . import project_archive as project
from .roi import ROI, fixed_roi, dragged_roi, fits, physical_size, overlaps
from .roi_archive import archive_key, encode_archive, decode_archive, group_color
from .legacy_annotations import candidates, read_caseviewer, read_mrxs_caseviewer, merge_reviewed
from .annotation_exchange import export_geojson, read_geojson, export_portable, read_portable, merge_portable, decode_geojson
from dataclasses import replace, asdict
import json
from .roi_export import export_bundle,export_batch,channel_aliases,ExportCancelled,display_specs,preview_display,ScaleStyle,roi_name
from .modal_task import run_modal_task
from .analysis_bridge import ENGINES,prepare_handoff,verify_handoff
from . import result_registry
from . import measurements as measure
from .display_recipe import BrightfieldStyle, adjust_rgb, make_recipe, parse_recipe
from .fluorescence import default_styles, compose, ChannelStyle, sample_histogram, auto_display_styles
from . import olyvia
from . import olyvia_write
from . import saiviewer
from .bioformats_reader import default_jar
from .reader import SyntheticReader, Region
from .geometry import scale_bar
from .preferences import DEFAULT_KEYS, encode_view, decode_view
from .magnification import objective_value, optical_to_zoom, zoom_to_optical, ZOOM_MIN, ZOOM_MAX
from .tiles import choose_level, visible_tiles
from .open_slide import open_slide, select_backend, BIOFORMATS, OPENSLIDE, TIFF

TILE=256
MAX_VISIBLE=192

# Independent Qt visual system; inspired by the companion workstation's
# navy/teal hierarchy, without importing its toolkit or code.
WORKSPACE_STYLE = """
QMainWindow { background:#f3f6fa; }
QWidget { color:#182b41; }
QMenuBar { background:#14263b; color:#eef5fa; padding:3px 7px; }
QMenuBar::item { background:transparent; padding:5px 9px; border-radius:4px; }
QMenuBar::item:selected { background:#28465d; }
QMenu { background:white; color:#182b41; border:1px solid #dbe3ec; padding:4px; }
QMenu::item { padding:6px 24px 6px 10px; }
QMenu::item:selected { background:#d9edf0; color:#123b43; }
QToolBar { background:#ffffff; border:0; border-bottom:1px solid #dbe3ec; spacing:3px; padding:3px 6px; }
QToolBar::separator { background:#dbe3ec; width:1px; margin:3px 4px; }
QToolButton { background:transparent; border:1px solid transparent; border-radius:5px; padding:4px 6px; }
QToolButton:hover { background:#e8f1f4; border-color:#cee1e5; }
QToolButton:pressed,QToolButton:checked { background:#d9edf0; color:#086d75; }
QPushButton { background:#ffffff; border:1px solid #cdd8e4; border-radius:5px; padding:5px 7px; }
QPushButton:hover { background:#e8f1f4; border-color:#9abfc5; }
QPushButton:pressed { background:#d9edf0; }
QPushButton[role="primary"],QToolButton[role="primary"] { background:#087e86; border:1px solid #087e86; color:white; font-weight:600; }
QPushButton[role="primary"]:hover,QToolButton[role="primary"]:hover { background:#096b73; }
QPushButton:disabled,QToolButton:disabled { color:#94a3b8; }
QDockWidget { font-weight:600; color:#182b41; }
QDockWidget::title { background:#e6edf5; padding:7px 8px; border-bottom:1px solid #dbe3ec; }
QDockWidget#bioslide_slides::title,QDockWidget#bioslide_navigator::title { background:#dce6ef; color:#182b41; }
QListWidget#slideList { background:#f7fafc; color:#182b41; border:0; }
QListWidget#slideList::item { padding:8px 5px; }
QListWidget#slideList::item:selected { background:#d9edf0; color:#153b44; }
QListWidget#slideList::item:hover { background:#e6edf5; }
QMainWindow::separator { background:#dbe3ec; width:5px; height:5px; }
QMainWindow::separator:hover { background:#7cb8bf; }
QTabBar::tab { background:#e6edf5; border:1px solid #dbe3ec; padding:6px 9px; color:#526477; }
QTabBar::tab:selected { background:white; color:#087e86; border-bottom:2px solid #087e86; }
QScrollArea { border:0; background:white; }
QListWidget,QLineEdit,QDoubleSpinBox,QSpinBox,QComboBox,QKeySequenceEdit { background:white; border:1px solid #cdd8e4; border-radius:4px; selection-background-color:#cfe8ea; selection-color:#153b44; }
QLineEdit,QDoubleSpinBox,QSpinBox,QComboBox,QKeySequenceEdit { padding:3px; }
QLineEdit:focus,QDoubleSpinBox:focus,QComboBox:focus { border-color:#087e86; }
QListWidget::item { padding:4px; }
QListWidget::item:selected { background:#d9edf0; color:#153b44; }
QSlider::groove:horizontal { height:5px; background:#dbe3ec; border-radius:2px; }
QSlider::sub-page:horizontal { background:#087e86; border-radius:2px; }
QSlider::handle:horizontal { background:#087e86; border:1px solid white; width:13px; margin:-5px 0; border-radius:7px; }
QSlider::handle:horizontal:disabled { background:#9aabb8; }
QStatusBar { background:#e8eef5; color:#526477; border-top:1px solid #dbe3ec; }
QLabel#workspaceBrand { color:#087e86; font-weight:700; font-size:14px; padding:0 6px; }
QLabel#workspaceHint { color:#64748b; }
"""


def preview_rgb(pixels):
    """Fixed dtype range, no per-tile auto-contrast; display only."""
    dtype=pixels.dtype
    # Exact fast paths for the most common scanner bit depths.
    # 65535 is odd, so no half-integer rounding tie exists.
    if dtype.kind=="u" and dtype.itemsize==1:
        rgb=pixels
    elif dtype.kind=="u" and dtype.itemsize==2:
        # 65535 = 255 * 257; nearest integer division by 257.
        rgb=((pixels.astype(np.uint32)+128)//257).astype(np.uint8)
    else:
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
    # Always return independent display pixels, including a contiguous 1x1 RGB input.
    return np.array(rgb.transpose(1,2,0),order='C',copy=True)


def read_preview(reader,region,channels,styles=None,brightfield=None):
    if styles is None:
        rgb=preview_rgb(reader.read_region(region,channels))
        return adjust_rgb(rgb,brightfield) if brightfield is not None and channels==(0,1,2) else rgb
    enabled=tuple(i for i,s in enumerate(styles) if s.enabled)
    if not enabled:
        return np.zeros((region.height,region.width,3),dtype=np.uint8)
    # Read one plane at a time to bound native output and compositor memory.
    return compose((reader.read_region(region,[i])[0] for i in enabled),
                   tuple(styles[i] for i in enabled),region.height,region.width)


class SlideCanvas(QWidget):
    changed=Signal()
    error=Signal(str)
    overview_ready=Signal(object,str)
    histogram_ready=Signal(int,object,str)
    rois_changed=Signal()
    roi_selected=Signal(int)
    roi_multi_selected=Signal()
    measurements_changed=Signal()
    roi_notice=Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setMinimumSize(320,240)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self.roi_hover=None
        self._roi_move=None
        self._roi_transform=None
        self.transform_enabled=False
        self._space_pan=False
        self._space_drag=False
        self._move_history=[]
        self._roi_copy=None
        self.move_guard=lambda:True
        self.reader=None
        self.external_read=False
        self.center=QPointF()
        self.angle=0.0
        self.flip_x=False
        self.flip_y=False
        self.zoom=1.0  # logical screen pixels per level-zero pixel
        self.channels=(0,)
        self.fluorescence=None
        self.brightfield=None
        self.level=0
        self.cache=TileCache(max_bytes=64*1024**2,max_items=256)
        self.regions=()
        self.pending=deque()
        self.message=""
        self._drag=None
        self.rois=[]
        self.measurements=[]
        self.measure_points=[]
        self.measure_visible=True
        self.measure_valid=True
        self.history_preview=[]
        self.history_reviewed=True
        self.next_group=""
        self.allow_overlap_once=False
        self.roi_mode='pan'
        self.roi_width=512.
        self.roi_height=512.
        self.roi_angle=0.
        self.roi_start=None
        self.roi_end=None
        self.selected_roi=-1
        self.selected_uids=set()
        self.pan_button=Qt.MouseButton.LeftButton
        self.wheel_inverted=False
        self._executor=None
        self._future=None
        self._job=None
        self._overview=None
        self._stats=None
        self._epoch=0
        self.timer=QTimer(self)
        self.timer.setInterval(8)
        self.timer.timeout.connect(self.load_next)

    def set_reader(self,reader):
        self.cancel_roi_move()
        self._roi_transform=None
        self.transform_enabled=False
        self._space_pan=self._space_drag=False
        self._drag=None
        self._move_history.clear()
        self._roi_copy=None
        self.timer.stop()
        self.pending.clear()
        self.regions=()
        self._epoch+=1
        self._overview=None
        self._stats=None
        self.cache.clear()
        self.wait_for_read()
        if self.reader is not None:
            self.reader.close()
        self.reader=reader
        self.result_overlay=None
        self.measurements=[]
        self.measure_points=[]
        self.measure_valid=True
        self.measurements_changed.emit()
        self.history_preview=[]
        self.rois=[]
        self.selected_roi=-1
        self.selected_uids.clear()
        self.roi_start=self.roi_end=None
        self.rois_changed.emit()
        self.fluorescence=None
        self.brightfield=None
        self.channels=(0,)
        self.angle=0.0
        self.flip_x=False
        self.flip_y=False
        if reader is not None:
            names=tuple(x.lower() for x in reader.info.channels)
            if names[:3]==("red","green","blue"):
                self.channels=(0,1,2)
            self.fit()
        else:
            self.message=""
            self.update()
            self.changed.emit()

    @staticmethod
    def rotate(p,angle):
        rad=math.radians(angle)
        c,s=math.cos(rad),math.sin(rad)
        return QPointF(c*p.x()-s*p.y(),s*p.x()+c*p.y())

    def mirror(self,p):
        return QPointF(-p.x() if self.flip_x else p.x(),-p.y() if self.flip_y else p.y())

    def inverse_vector(self,p):
        return self.mirror(self.rotate(p,-self.angle))

    def toggle_flip(self,axis):
        if axis=="x":
            self.flip_x=not self.flip_x
        elif axis=="y":
            self.flip_y=not self.flip_y
        else:
            raise ValueError("unknown flip axis")
        self.refresh()

    def reset_orientation(self):
        self.flip_x=self.flip_y=False
        self.set_angle(0)

    def bounds(self):
        corners=[self.image_at(QPointF(x,y)) for x,y in
                 ((0,0),(self.width(),0),(0,self.height()),(self.width(),self.height()))]
        return (min(p.x() for p in corners),min(p.y() for p in corners),
                max(p.x() for p in corners),max(p.y() for p in corners))

    def image_at(self,p):
        offset=p-QPointF(self.width()/2,self.height()/2)
        return self.center+self.inverse_vector(offset/self.zoom)

    def screen_at(self,p):
        return self.rotate(self.mirror(p-self.center),self.angle)*self.zoom+QPointF(self.width()/2,self.height()/2)

    def set_angle(self,angle):
        if not math.isfinite(angle):
            raise ValueError("invalid rotation")
        self.angle=(angle+180)%360-180
        self.refresh()

    def view_state(self):
        return (QPointF(self.center),self.zoom,self.angle,self.channels,self.flip_x,self.flip_y)

    def restore_state(self,state):
        center,zoom,angle,channels,self.flip_x,self.flip_y=state
        self.center=QPointF(center)
        self.zoom=zoom
        self.angle=angle
        self.set_channels(channels)

    def fit(self):
        if self.reader is None:
            return
        lv=self.reader.info.levels[0]
        self.center=QPointF(lv.width/2,lv.height/2)
        rad=math.radians(self.angle)
        c,s=abs(math.cos(rad)),abs(math.sin(rad))
        w,h=c*lv.width+s*lv.height,s*lv.width+c*lv.height
        self.zoom=min(self.width()/w,self.height()/h)*.95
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
        dpr=self.devicePixelRatioF()
        self.zoom=min(ZOOM_MAX/dpr,max(ZOOM_MIN/dpr,self.zoom*factor))
        self.center=anchor-self.inverse_vector((p-QPointF(self.width()/2,self.height()/2))/self.zoom)
        self.refresh()

    def set_channels(self,channels):
        if self.reader is None:
            return
        channels=tuple(channels)
        if len(channels) not in (1,3) or len(set(channels))!=len(channels) or any(
                not 0<=c<len(self.reader.info.channels) for c in channels):
            raise ValueError("invalid preview channel selection")
        if channels==self.channels and self.fluorescence is None:
            self.refresh();return
        self.channels=channels
        self.fluorescence=None
        if channels!=(0,1,2):self.brightfield=None
        self._epoch+=1
        self._overview=None
        self._stats=None
        self.cache.clear()
        self.refresh()

    def set_fluorescence(self,styles):
        if self.reader is None:
            return
        if styles is not None:
            styles=tuple(styles)
            if len(styles)!=len(self.reader.info.channels) or any(not isinstance(s,ChannelStyle) for s in styles):
                raise ValueError("invalid fluorescence display settings")
        if styles==self.fluorescence:return
        self.fluorescence=styles
        if styles is not None:self.brightfield=None
        self._epoch+=1
        self._overview=None
        self._stats=None
        self.cache.clear()
        self.refresh()

    def set_brightfield(self,style):
        if style is not None and (self.reader is None or self.channels!=(0,1,2) or self.fluorescence is not None):
            raise ValueError("明场调色需要RGB显示模式")
        if style==self.brightfield:return
        self.brightfield=style
        self._epoch+=1
        self._overview=None
        self._stats=None
        self.cache.clear()
        self.refresh()

    @property
    def busy(self):
        return bool(self.pending or self._future is not None or self._overview is not None or self._stats is not None)

    def wait_for_read(self):
        # Never close a reader while its native decoder is active. This may
        # wait for one slow operation on file switch/close, not a whole queue.
        if self._future is not None:
            self._future.cancel()
            try:
                self._future.result()
            except Exception:
                pass
        self._future=None
        self._job=None

    def shutdown(self):
        self.set_reader(None)
        if self._executor is not None:
            self._executor.shutdown(wait=True,cancel_futures=True)
            self._executor=None

    def request_histogram(self,index):
        if self.reader is None or not 0<=index<len(self.reader.info.channels):
            return
        self._stats=(self._epoch,index,self.channels)
        self.timer.start()

    def request_overview(self,region):
        self._overview=(self._epoch,region,self.channels)
        if not self.timer.isActive():
            self.timer.start()

    def refresh(self):
        self.pending.clear()
        self.regions=()
        self.message=""
        if self.reader is None:
            self.timer.stop()
            self.update()
            return
        # Select coarser pyramid level if viewport tile cap would be exceeded.
        preferred=choose_level(self.reader.info,1/self.zoom)
        self.level=preferred
        for level in range(preferred,len(self.reader.info.levels)):
            try:
                self.regions=visible_tiles(self.reader.info,level,self.bounds(),
                                           TILE,max_tiles=MAX_VISIBLE)
                self.level=level
                break
            except ValueError:
                continue
        else:
            self.message="当前视野超过瓦片预算；请放大浏览。"
        # Prioritize viewport center. Only submit one decoder operation at a time.
        lv=self.reader.info.levels[self.level]
        def distance(r):
            return ((r.x+r.width/2)*lv.downsample_x-self.center.x())**2+((r.y+r.height/2)*lv.downsample_y-self.center.y())**2
        for r in sorted(self.regions,key=distance):
            job=("tile",self._epoch,r,self.channels)
            if self.cache.get((r,self.channels)) is None and job!=self._job:
                self.pending.append(r)
        if self.busy:
            # Do not reset the polling deadline on every mouse move.
            if not self.timer.isActive():self.timer.start()
        else:
            self.timer.stop()
        self.update()
        self.changed.emit()

    def load_next(self):
        if getattr(self,'external_read',False):
            return
        if self.reader is None:
            self.timer.stop()
            return
        if self._future is not None:
            if not self._future.done():
                return
            kind,epoch,region,channels=self._job
            future=self._future
            self._future=None
            self._job=None
            current=epoch==self._epoch and channels==self.channels
            if current and (kind in ("overview","histogram") or region in self.regions):
                try:
                    rgb=future.result()
                    if kind=="histogram":
                        self.histogram_ready.emit(region,rgb,"")
                    elif kind=="overview":
                        self.overview_ready.emit(rgb,"")
                    else:
                        self.cache.put((region,channels),rgb)
                except Exception as exc:
                    if kind=="histogram":
                        self.histogram_ready.emit(region,None,str(exc))
                    elif kind=="overview":
                        self.overview_ready.emit(None,f"缩略图读取失败：{exc}")
                    else:
                        self.pending.clear()
                        self.message=f"瓦片读取失败：{exc}"
                        self.error.emit(self.message)
            self.update()
            self.changed.emit()
        if self._stats is not None:
            epoch,region,channels=self._stats
            self._stats=None
            self._job=("histogram",epoch,region,channels)
        elif self._overview is not None:
            epoch,region,channels=self._overview
            self._overview=None
            self._job=("overview",epoch,region,channels)
        elif self.pending:
            region=self.pending.popleft()
            self._job=("tile",self._epoch,region,self.channels)
        else:
            self.timer.stop()
            return
        if self._executor is None:
            self._executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="bioslide-decode")
        reader=self.reader
        channels=self._job[3]
        if self._job[0]=="histogram":
            self._future=self._executor.submit(sample_histogram,reader,region)
        else:
            self._future=self._executor.submit(read_preview,reader,region,channels,self.fluorescence,self.brightfield)

    def configure_roi(self,mode,width=512,height=512,angle=0):
        if mode not in ("pan","free","pixels","micrometres","measure-line","measure-polygon","move"):
            raise ValueError("unknown ROI mode")
        self.cancel_roi_move()
        self._roi_transform=None
        self._space_pan=self._space_drag=False
        self._roi_copy=None
        if mode!=self.roi_mode:self.measure_points=[]
        self.roi_mode=mode
        self.roi_width,self.roi_height,self.roi_angle=width,height,angle
        self.roi_start=self.roi_end=None
        self.roi_hover=None
        self._drag=None
        self.unsetCursor()
        self.update()

    def add_measurement_point(self,point):
        if not self.measure_valid or self.reader is None:
            raise ValueError("测量归档存在冲突或无切片")
        x,y=point.x(),point.y()
        lv=self.reader.info.levels[0]
        if not (0<=x<=lv.width and 0<=y<=lv.height):raise ValueError("测量点超出切片")
        if len(self.measure_points)>=measure.MAX_POINTS:raise ValueError("顶点最多256个")
        p=(x,y)
        if p in self.measure_points:raise ValueError("顶点重复")
        self.measure_points.append(p)
        if self.roi_mode=="measure-line" and len(self.measure_points)==2:
            self.finish_measurement()
        self.update()

    def finish_measurement(self):
        if self.reader is None or not self.measure_valid:raise ValueError("测量归档不可写")
        if len(self.measurements)>=measure.MAX_RECORDS:raise ValueError("每张切片最多500条测量")
        kind="line" if self.roi_mode=="measure-line" else "polygon"
        row=measure.Measurement(kind,tuple(self.measure_points),group=self.next_group)
        measure.validate([row],self.reader.info)
        self.measurements.append(row)
        self.measure_points=[]
        self.measurements_changed.emit()
        self.roi_notice.emit("测量已记录："+measure.summary(row,self.reader.info))
        self.update()

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Space and self.reader is not None:
            if not event.isAutoRepeat():
                self.cancel_roi_move()
                self._roi_transform=None
                self.roi_start=self.roi_end=None
                self._space_pan=True
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                self.update()
            event.accept();return
        if event.key()==Qt.Key.Key_Escape and self._roi_transform is not None:
            self._roi_transform=None;self.roi_hover=None
            self.unsetCursor();self.update();event.accept();return
        if event.key()==Qt.Key.Key_Escape and self._roi_copy is not None:
            self._roi_copy=None;self.roi_hover=None;self.unsetCursor()
            self.update();event.accept();return
        if event.key()==Qt.Key.Key_Escape and self._roi_move is not None:
            self.cancel_roi_move();event.accept();return
        if event.key()==Qt.Key.Key_Escape and (self.roi_start is not None or self.roi_hover is not None):
            self.roi_start=self.roi_end=self.roi_hover=None
            self.update();event.accept();return
        if event.key()==Qt.Key.Key_Escape and self.measure_points:
            self.measure_points=[]
            self.update();event.accept();return
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and self.roi_mode=="measure-polygon":
            try:self.finish_measurement()
            except ValueError as exc:self.error.emit(str(exc))
            event.accept();return
        if self.roi_mode in ("move","free","pixels","micrometres") and self._roi_move is None and self._roi_transform is None and not self._space_pan and self._roi_copy is None and self.roi_start is None:
            if event.key()==Qt.Key.Key_Z and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.undo_roi_move();event.accept();return
            if event.key()==Qt.Key.Key_D and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.arm_roi_copy();event.accept();return
            directions={Qt.Key.Key_Left:(-1,0),Qt.Key.Key_Right:(1,0),
                        Qt.Key.Key_Up:(0,-1),Qt.Key.Key_Down:(0,1)}
            if event.key() in directions:
                dx,dy=directions[event.key()]
                step=10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
                # Arrow keys follow screen directions, not the possibly rotated source axes.
                delta=self.inverse_vector(QPointF(dx*step,dy*step))
                self.nudge_roi(delta.x(),delta.y());event.accept();return
        super().keyPressEvent(event)

    def keyReleaseEvent(self,event):
        if event.key()==Qt.Key.Key_Space and self._space_pan:
            if not event.isAutoRepeat():
                self._space_pan=self._space_drag=False
                self._drag=None
                self.unsetCursor();self.update()
            event.accept();return
        super().keyReleaseEvent(event)

    def focusOutEvent(self,event):
        self._space_pan=self._space_drag=False
        self._drag=None
        self._roi_transform=None
        self.cancel_roi_move()
        self.roi_start=self.roi_end=None
        super().focusOutEvent(event)

    def set_transform_enabled(self,enabled):
        self.transform_enabled=bool(enabled)
        self._roi_transform=None
        self.update()

    def transform_handles(self):
        if len(self.selected_uids)>1:return {}
        i=self.selected_roi
        if (not self.transform_enabled or self._space_pan or self._roi_copy is not None
                or self.roi_mode not in ("free","pixels","micrometres","move")
                or not 0<=i<len(self.rois)):
            return {}
        r=self.rois[i]
        if r.legacy_source or r.export_count:return {}
        handles={}
        for sx,sy in ((-1,-1),(0,-1),(1,-1),(-1,0),(1,0),(-1,1),(0,1),(1,1)):
            d=self.rotate(QPointF(sx*r.width/2,sy*r.height/2),r.angle)
            handles[(sx,sy)]=self.screen_at(QPointF(r.cx,r.cy)+d)
        top=handles[(0,-1)]
        center=self.screen_at(QPointF(r.cx,r.cy))
        v=top-center
        length=math.hypot(v.x(),v.y())
        if length>0:handles["rotate"]=top+v*(24/length)
        return handles

    def transform_hit(self,pos):
        handles=self.transform_handles()
        for key,point in handles.items():
            if math.hypot((pos-point).x(),(pos-point).y())<=7:return key
        return None

    def begin_transform(self,handle,pos):
        i=self.selected_roi
        if not 0<=i<len(self.rois):return
        r=self.rois[i]
        if self.external_read or not self.history_reviewed or self.history_preview or r.legacy_source or r.export_count:return
        self._roi_transform=(i,r,handle,self.image_at(pos))
        self.roi_hover=pos
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def transform_candidate(self,pos):
        if self._roi_transform is None or self.reader is None:return None
        i,r,handle,anchor=self._roi_transform
        if not 0<=i<len(self.rois) or self.rois[i]!=r:return None
        center=QPointF(r.cx,r.cy)
        target=self.image_at(pos)
        if handle=="rotate":
            a=anchor-center;b=target-center
            if math.hypot(b.x(),b.y())<1:return r,False
            angle=r.angle+math.degrees(math.atan2(b.y(),b.x())-math.atan2(a.y(),a.x()))
            geom=fixed_roi(r.cx,r.cy,r.width,r.height,angle,"pixels",self.reader.info)
        else:
            sx,sy=handle
            delta=self.rotate(target-anchor,-r.angle)
            width=r.width+sx*delta.x()
            height=r.height+sy*delta.y()
            if min(width,height)<1:return r,False
            # Round dimensions first; keep the opposite edge/corner anchored.
            width=max(1,math.floor(width+.5));height=max(1,math.floor(height+.5))
            shift=self.rotate(QPointF(sx*(width-r.width)/2,sy*(height-r.height)/2),r.angle)
            p=center+shift
            geom=fixed_roi(p.x(),p.y(),width,height,r.angle,"pixels",self.reader.info)
        candidate=replace(r,cx=geom.cx,cy=geom.cy,width=geom.width,height=geom.height,angle=geom.angle)
        return candidate,self.can_move_roi(i,candidate)

    def finish_transform(self,pos):
        state=self._roi_transform
        result=self.transform_candidate(pos)
        self._roi_transform=None;self.roi_hover=None
        self.unsetCursor();self.update()
        if state is None or result is None:return
        candidate,ok=result
        if not ok:
            self.error.emit("尺寸或角度调整不可用，保留原ROI。");return
        self.commit_roi_move(state[0],candidate)

    def draw_measurements(self,p):
        if self.measure_visible:
            for i,row in enumerate(self.measurements,1):
                points=QPolygonF([self.screen_at(QPointF(*q)) for q in row.points])
                p.setPen(QPen(QColor("#f5a65b"),2))
                if row.kind=="line":p.drawPolyline(points)
                else:p.drawPolygon(points)
                p.drawText(points[0]+QPointF(4,14),f"M{i} · {row.label or measure.summary(row,self.reader.info)}")
        if self.measure_points:
            points=QPolygonF([self.screen_at(QPointF(*q)) for q in self.measure_points])
            p.setPen(QPen(QColor("#ffdd66"),2,Qt.PenStyle.DashLine))
            p.drawPolyline(points)
            for q in points:p.drawEllipse(q,3,3)

    def cancel_roi_move(self):
        self._roi_move=None
        self.roi_hover=None
        self.unsetCursor()
        self.update()

    def roi_at(self,pos):
        for i in reversed(range(len(self.rois))):
            polygon=QPolygonF([self.screen_at(QPointF(x,y)) for x,y in self.rois[i].corners()])
            if polygon.containsPoint(pos,Qt.FillRule.OddEvenFill):
                return i
        return -1

    def move_candidate(self,pos):
        if self._roi_move is None or self.reader is None:return None
        index,original,anchor=self._roi_move
        if not 0<=index<len(self.rois) or self.rois[index]!=original:return None
        delta=self.image_at(pos)-anchor
        # Snap an axis-aligned ROI to source pixel edges, without changing its
        # width, height, angle, identity, annotations or export history.
        candidate=self.translated_roi(original,delta.x(),delta.y())
        return candidate,self.can_move_roi(index,candidate)

    def translated_roi(self,original,dx,dy):
        geometry=fixed_roi(original.cx+dx,original.cy+dy,original.width,
                           original.height,original.angle,"pixels",self.reader.info)
        return replace(original,cx=geometry.cx,cy=geometry.cy)

    def can_move_roi(self,index,candidate):
        if self.reader is None or not 0<=index<len(self.rois):return False
        original=self.rois[index]
        return (not self.external_read and self.history_reviewed and not self.history_preview
                and not original.legacy_source and not original.export_count
                and fits(candidate,self.reader.info)
                and not overlaps(candidate,[r for i,r in enumerate(self.rois) if i!=index]))

    def commit_roi_move(self,index,candidate,*,record=True):
        if not self.can_move_roi(index,candidate):
            self.error.emit("目标不可放置：越界、重叠或ROI已锁定。原位置未改变。")
            return False
        original=self.rois[index]
        if candidate==original:return False
        if not self.move_guard():
            self.error.emit("归档冲突，移动已取消。")
            return False
        self.rois[index]=candidate
        self.selected_roi=index
        if record:
            self._move_history.append((original,candidate))
            self._move_history=self._move_history[-50:]
        self.rois_changed.emit()
        self.update()
        return True

    def nudge_roi(self,dx,dy):
        if len(self.selected_uids)>1:
            self.error.emit("请只选择一个ROI进行位置微调。");return
        i=self.selected_roi
        if self.reader is None or not 0<=i<len(self.rois):return
        self.commit_roi_move(i,self.translated_roi(self.rois[i],dx,dy))

    def undo_roi_move(self):
        if not self._move_history:return
        original,current=self._move_history[-1]
        i=next((j for j,r in enumerate(self.rois) if r==current),-1)
        if i<0:
            self._move_history.pop()
            self.error.emit("ROI已删除、修改或导出，不能撤销该次移动。")
            return
        if self.commit_roi_move(i,original,record=False):self._move_history.pop()

    def arm_roi_copy(self):
        if len(self.selected_uids)>1:
            self.error.emit("请只选择一个ROI复制尺寸。");return
        i=self.selected_roi
        if self.reader is None or not 0<=i<len(self.rois):return
        if self.rois[i].legacy_source:
            self.error.emit("历史保护区不能复制为新ROI。");return
        if self.external_read or not self.history_reviewed or self.history_preview:return
        self.cancel_roi_move()
        self.roi_start=self.roi_end=None
        self._roi_copy=self.rois[i]
        self.setFocus()
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.roi_notice.emit("复制尺寸与角度：移动鼠标预览，点击创建独立新ROI，Esc取消。")

    def copy_candidate(self,pos):
        if self._roi_copy is None or self.reader is None:return None
        r=self._roi_copy
        p=self.image_at(pos)
        geom=fixed_roi(p.x(),p.y(),r.width,r.height,r.angle,"pixels",self.reader.info)
        new=replace(geom,group=r.group)
        ok=(not self.external_read and self.history_reviewed and not self.history_preview
            and len(self.rois)<500 and fits(new,self.reader.info) and not overlaps(new,self.rois))
        return new,ok

    def place_roi_copy(self,pos):
        result=self.copy_candidate(pos)
        if result is None:return
        roi,ok=result
        if not ok:
            self.error.emit("复制位置不可用：请移至不重叠且未越界的位置。")
            return
        if not self.move_guard():return
        self._roi_copy=None
        self.roi_hover=None
        self.unsetCursor()
        self.add_roi(roi)

    def begin_roi_move(self,pos):
        index=self.roi_at(pos)
        if index<0:return
        self.selected_roi=index
        self.selected_uids={self.rois[index].uid}
        self.roi_selected.emit(index)
        self.update()
        roi=self.rois[index]
        if roi.legacy_source or roi.export_count:
            self.error.emit("历史保护或已导出的ROI已锁定；请另建新ROI。")
            return
        if self.external_read or not self.history_reviewed or self.history_preview:
            self.error.emit("请先完成读取并核对历史标注。")
            return
        self._roi_move=(index,roi,self.image_at(pos))
        self.roi_hover=pos
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def finish_roi_move(self,pos):
        state=self._roi_move
        result=self.move_candidate(pos)
        self.cancel_roi_move()
        self.roi_hover=None
        if state is None or result is None:return
        index,original,_=state
        candidate,ok=result
        if candidate==original:return
        if not ok:
            self.error.emit("移动未完成：目标越界、与其他ROI重叠或历史状态未确认，已保留原位置。")
            return
        self.commit_roi_move(index,candidate)

    def add_roi(self,roi,*,allow_overlap=False):
        if self.reader is None or not fits(roi,self.reader.info):
            raise ValueError("ROI超出切片边界；请重新选择")
        if len(self.rois)>=500:
            raise ValueError("每张切片最多保存500个ROI")
        hits=overlaps(roi,self.rois)
        if hits:
            if any(self.rois[i].legacy_source for i,_,_ in hits):
                raise ValueError('与历史保护区重叠；即使允许普通 ROI 重叠，也不能覆盖历史取样区域。')
            i,new_ratio,old_ratio=max(hits,key=lambda h:h[1])
            other=self.rois[i]
            message=f"与ROI {i+1}（{other.group or '未分组'}）重叠：新框 {new_ratio:.1%}，旧框 {old_ratio:.1%}"
            if not (allow_overlap or self.allow_overlap_once):
                raise ValueError(message+"；已阻止重复选区。")
            self.roi_notice.emit(message+"；已按允许重叠设置保留。")
        if self.next_group and not roi.group:
            roi=replace(roi,group=self.next_group)
        self.allow_overlap_once=False
        self.rois.append(roi)
        self.selected_roi=len(self.rois)-1
        self.selected_uids={roi.uid}
        self.rois_changed.emit()
        self.update()

    def edit_roi(self,index,group,label,note):
        if 0<=index<len(self.rois):
            self.rois[index]=replace(self.rois[index],group=group.strip(),label=label.strip(),note=note.strip())
            self.rois_changed.emit()
            self.update()

    def mark_exported(self,uid):
        for i,r in enumerate(self.rois):
            if r.uid==uid:
                self.rois[i]=replace(r,export_count=r.export_count+1)
                self.rois_changed.emit()
                self.update()
                break

    def delete_roi(self,index):
        if 0<=index<len(self.rois):
            removed=self.rois.pop(index)
            self.selected_uids.discard(removed.uid)
            self.selected_roi=min(index,len(self.rois)-1)
            self.rois_changed.emit()
            self.update()

    def toggle_roi_selection(self,index):
        if not 0<=index<len(self.rois):return
        uid=self.rois[index].uid
        if uid in self.selected_uids:self.selected_uids.remove(uid)
        else:self.selected_uids.add(uid)
        self.selected_roi=index if uid in self.selected_uids else next((i for i,r in enumerate(self.rois) if r.uid in self.selected_uids),-1)
        self.roi_multi_selected.emit()
        self.update()

    def selected_indices(self):
        return [i for i,r in enumerate(self.rois) if r.uid in self.selected_uids]

    def batch_edit_rois(self,indices,*,group=None,note=None):
        ids=sorted(set(indices))
        if not ids or group is None and note is None:return False
        if any(not 0<=i<len(self.rois) or self.rois[i].legacy_source or self.rois[i].export_count for i in ids):
            self.error.emit("批量编辑仅允许未导出的新ROI；请取消选择锁定区域。")
            return False
        if self.external_read or not self.history_reviewed or self.history_preview or not self.move_guard():return False
        updates={i:replace(self.rois[i],group=self.rois[i].group if group is None else group.strip(),note=self.rois[i].note if note is None else note.strip()) for i in ids}
        self.rois=[updates.get(i,r) for i,r in enumerate(self.rois)]
        self.rois_changed.emit();self.update();return True

    def batch_delete_rois(self,indices):
        ids=set(indices)
        if not ids or any(not 0<=i<len(self.rois) or self.rois[i].legacy_source or self.rois[i].export_count for i in ids):
            self.error.emit("批量删除仅允许未导出的新ROI。")
            return False
        if self.external_read or not self.history_reviewed or self.history_preview or not self.move_guard():return False
        self.rois=[r for i,r in enumerate(self.rois) if i not in ids]
        self.selected_uids.clear();self.selected_roi=-1
        self.rois_changed.emit();self.update();return True

    def focus_roi(self,index):
        if 0<=index<len(self.rois):
            roi=self.rois[index]
            self.selected_roi=index
            self.selected_uids={roi.uid}
            self.roi_selected.emit(index)
            self.center=QPointF(roi.cx,roi.cy)
            self.refresh()

    def roi_from_drag(self,start,end):
        # Screen-aligned rectangle expressed in immutable source coordinates.
        a=self.image_at(start)
        b=self.image_at(end)
        u=self.inverse_vector(QPointF(1,0))
        angle=math.degrees(math.atan2(u.y(),u.x()))
        return dragged_roi((a.x(),a.y()),(b.x(),b.y()),
                           abs(end.x()-start.x())/self.zoom,
                           abs(end.y()-start.y())/self.zoom,angle)

    def fallback_regions(self):
        """Use only existing, coarser tiles of this reader and display epoch.
        Never request extra decodes or retain another full-slide image.
        """
        if self.reader is None or not self.regions or not any(
                self.cache.peek((r,self.channels)) is None for r in self.regions):
            return ()
        bounds=self.bounds()
        for level in range(self.level+1,len(self.reader.info.levels)):
            try:
                candidates=visible_tiles(self.reader.info,level,bounds,TILE,max_tiles=MAX_VISIBLE)
            except ValueError:
                continue
            ready=tuple(r for r in candidates if self.cache.peek((r,self.channels)) is not None)
            if ready:return ready
        return ()

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.fillRect(self.rect(),QColor("#121820"))
            if self.reader is None:
                p.setPen(QColor("#bac7d5"))
                p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"打开切片，或启动合成数据演示")
                return
            lv=self.reader.info.levels[self.level]
            p.save()
            p.translate(self.width()/2,self.height()/2)
            p.rotate(self.angle)
            p.scale(-self.zoom if self.flip_x else self.zoom,-self.zoom if self.flip_y else self.zoom)
            p.translate(-self.center.x(),-self.center.y())
            fallback=self.fallback_regions()
            # Fine tiles replace the transitional coarse preview in source coordinates.
            for r in (*fallback,*self.regions):
                a=self.cache.peek((r,self.channels))
                if a is None:
                    continue
                tile_lv=self.reader.info.levels[r.level]
                image=QImage(a.data,r.width,r.height,a.strides[0],QImage.Format.Format_RGB888)
                dst=QRectF(r.x*tile_lv.downsample_x,r.y*tile_lv.downsample_y,
                           r.width*tile_lv.downsample_x,r.height*tile_lv.downsample_y)
                p.drawImage(dst,image)
            overlay=getattr(self,"result_overlay",None)
            if overlay is not None:
                roi,image=overlay
                if any(r.uid==roi["uid"] and r.cx==roi["cx"] and r.cy==roi["cy"] and r.width==roi["width"] and r.height==roi["height"] and r.angle==0 for r in self.rois):
                    p.save()
                    p.setOpacity(getattr(self,"result_opacity",1.0))
                    p.drawImage(QRectF(roi["cx"]-roi["width"]/2,roi["cy"]-roi["height"]/2,roi["width"],roi["height"]),image)
                    p.restore()
            p.restore()
            self.draw_rois(p)
            self.draw_measurements(p)
            self.draw_scale(p)
            if fallback and not self.message:
                p.fillRect(QRectF(8,8,214,24),QColor(15,20,28,220))
                p.setPen(QColor("#f5ce8c"))
                p.drawText(QRectF(14,8,202,24),Qt.AlignmentFlag.AlignVCenter,"低分辨率预览 · 正在加载细节")
            if self.message:
                p.setPen(QColor("#f5ce8c"))
                p.drawText(self.rect().adjusted(12,12,-12,-12),
                           Qt.AlignmentFlag.AlignTop|Qt.TextFlag.TextWordWrap,self.message)
        finally:
            p.end()

    def draw_rois(self,p):
        for i,roi in enumerate(self.rois):
            points=[self.screen_at(QPointF(x,y)) for x,y in roi.corners()]
            p.setPen(QPen(QColor("#4d95ff" if roi.legacy_source else group_color(roi.group)),3 if i==self.selected_roi or roi.uid in self.selected_uids else 1))
            p.drawPolygon(QPolygonF(points))
            p.drawText(points[0]+QPointF(3,-4),("历史保护区 · " if roi.legacy_source else "")+f"ROI {i+1} · {roi.group or '未分组'}"+(f" · {roi.label}" if roi.label else "")+(" ✓" if roi.export_count else ""))
        for roi in self.history_preview:
            p.setPen(QPen(QColor("#fbe35c"),2,Qt.PenStyle.DashLine))
            p.drawPolygon(QPolygonF([self.screen_at(QPointF(x,y)) for x,y in roi.corners()]))
            p.setPen(QPen(QColor("#4d95ff"),1))
            p.drawPolygon(QPolygonF([self.screen_at(QPointF(x,y)) for x,y in roi.legacy_points]))
            p.drawText(self.screen_at(QPointF(roi.cx,roi.cy)),"待核对 · "+roi.legacy_name[:80])
        handles=self.transform_handles()
        if handles and self._roi_move is None:
            p.setPen(QPen(QColor("#54ded3"),1))
            if "rotate" in handles:p.drawLine(handles[(0,-1)],handles["rotate"])
            p.setBrush(QColor("#e4f5f5"))
            for key,point in handles.items():
                if key=="rotate":p.drawEllipse(point,4,4)
                else:p.drawRect(QRectF(point.x()-3,point.y()-3,6,6))
            p.setBrush(Qt.BrushStyle.NoBrush)
        if self._roi_transform is not None and self.roi_hover is not None:
            result=self.transform_candidate(self.roi_hover)
            if result is not None:
                roi,ok=result
                points=[self.screen_at(QPointF(x,y)) for x,y in roi.corners()]
                p.setPen(QPen(QColor("#54ded3" if ok else "#ff807c"),2,Qt.PenStyle.DashLine))
                p.drawPolygon(QPolygonF(points))
                p.drawText(points[0]+QPointF(3,-5),f"{roi.width} × {roi.height} px · {roi.angle:.1f}°" if ok else "不可放置")
        elif self._roi_copy is not None and self.roi_hover is not None:
            result=self.copy_candidate(self.roi_hover)
            if result is not None:
                roi,ok=result
                points=[self.screen_at(QPointF(x,y)) for x,y in roi.corners()]
                p.setPen(QPen(QColor("#54ded3" if ok else "#ff807c"),2,Qt.PenStyle.DashLine))
                p.drawPolygon(QPolygonF(points))
                p.drawText(points[0]+QPointF(3,-5),"点击复制ROI" if ok else "不可放置")
        elif self._roi_move is not None and self.roi_hover is not None:
            result=self.move_candidate(self.roi_hover)
            if result is not None:
                roi,ok=result
                points=[self.screen_at(QPointF(x,y)) for x,y in roi.corners()]
                p.setPen(QPen(QColor("#54ded3" if ok else "#ff807c"),2,Qt.PenStyle.DashLine))
                p.drawPolygon(QPolygonF(points))
                p.drawText(points[0]+QPointF(3,-5),"松开完成移动" if ok else "不可放置 · 保留原位置")
        elif self.roi_start is not None and self.roi_end is not None:
            p.setPen(QPen(QColor("#ffd65a"),1,Qt.PenStyle.DashLine))
            p.drawRect(QRectF(self.roi_start,self.roi_end).normalized())
        elif self.roi_hover is not None and self.roi_mode in ("pixels","micrometres") and self.roi_at(self.roi_hover)<0:
            candidate=self.fixed_roi_preview(self.roi_hover)
            if candidate is not None:
                roi,ok=candidate
                points=[self.screen_at(QPointF(x,y)) for x,y in roi.corners()]
                color=QColor("#54ded3" if ok else "#ff807c")
                p.setPen(QPen(color,2,Qt.PenStyle.DashLine))
                p.drawPolygon(QPolygonF(points))
                p.drawText(points[0]+QPointF(3,-5),
                           f"{roi.width:g} × {roi.height:g} px · "+("点击放置" if ok else "不可放置"))

    def fixed_roi_preview(self,pos):
        """Display-only ghost; no archive writes or pixel reads."""
        if self.reader is None or self.roi_mode not in ("pixels","micrometres"):
            return None
        point=self.image_at(pos)
        try:
            roi=fixed_roi(point.x(),point.y(),self.roi_width,self.roi_height,
                          self.roi_angle,self.roi_mode,self.reader.info)
        except ValueError:
            return None
        ok=(self.history_reviewed and len(self.rois)<500 and fits(roi,self.reader.info)
            and (self.allow_overlap_once or not overlaps(roi,self.rois)))
        return roi,ok

    def draw_scale(self,p):
        if not self.reader or self.width()<180:
            return
        info=self.reader.info
        bar=scale_bar(info.pixel_size_x_um,info.pixel_size_y_um,self.zoom,self.angle,min(140,self.width()/3))
        if bar is None:
            return
        length,pixels=bar
        label=f"{length:g} μm" if length<1000 else f"{length/1000:g} mm"
        x=self.width()-18-pixels
        y=self.height()-20
        p.fillRect(QRectF(x-8,y-25,pixels+16,34),QColor(15,20,28,210))
        p.setPen(QPen(QColor("white"),2))
        p.drawLine(QPointF(x,y),QPointF(x+pixels,y))
        p.drawText(QRectF(x-8,y-24,pixels+16,20),Qt.AlignmentFlag.AlignCenter,label)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.refresh()

    def wheelEvent(self,event):
        self._roi_transform=None
        if self._roi_move is not None:self.cancel_roi_move()
        if self.roi_start is not None:
            self.roi_start=self.roi_end=None
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        base=1.05 if event.modifiers() & Qt.KeyboardModifier.ControlModifier else 1.25
        delta=event.angleDelta().y()/120
        if not delta and not event.pixelDelta().isNull():
            delta=event.pixelDelta().y()/120
        if self.wheel_inverted:
            delta=-delta
        if delta:
            self.zoom_at(base**max(-32,min(32,delta)),event.position())
        event.accept()

    def mouseDoubleClickEvent(self,event):
        if self.roi_mode=="pan" and event.button()==Qt.MouseButton.LeftButton:
            self._drag=None
            self.unsetCursor()
            self.zoom_at(2,event.position())
            event.accept()

    def mousePressEvent(self,event):
        if self.reader is not None and self._space_pan and event.button()==Qt.MouseButton.LeftButton:
            self._drag=event.position();self._space_drag=True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept();return
        if self.reader is not None and event.button()==Qt.MouseButton.LeftButton and self.roi_mode in ("move","free","pixels","micrometres") and self._roi_copy is None and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.toggle_roi_selection(self.roi_at(event.position()))
            event.accept();return
        if self.reader is not None and event.button()==Qt.MouseButton.LeftButton:
            handle=self.transform_hit(event.position())
            if handle is not None:
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self.begin_transform(handle,event.position())
                event.accept();return
        if self.reader is not None and self._roi_copy is not None and event.button()==Qt.MouseButton.LeftButton:
            self.place_roi_copy(event.position());event.accept();return
        if self.reader is not None and event.button()==Qt.MouseButton.LeftButton and (
                self.roi_mode=="move" or (self.roi_mode in ("pixels","micrometres","free") and self.roi_at(event.position())>=0)):
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.begin_roi_move(event.position())
            event.accept();return
        if self.reader is not None and self.roi_mode.startswith("measure-"):
            if event.button()==Qt.MouseButton.LeftButton:
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                try:self.add_measurement_point(self.image_at(event.position()))
                except ValueError as exc:
                    if self.roi_mode=="measure-line" and len(self.measure_points)>=2:self.measure_points=[]
                    self.error.emit(str(exc));self.update()
                event.accept();return
            if event.button()==Qt.MouseButton.RightButton and self.roi_mode=="measure-polygon":
                try:self.finish_measurement()
                except ValueError as exc:self.error.emit(str(exc))
                event.accept();return
        if self.reader is not None and self.roi_mode!="pan" and event.button()==Qt.MouseButton.LeftButton:
            try:
                if not self.history_reviewed:
                    raise ValueError("历史标注状态未确认；请先在ROI面板核对历史区域")
                if self.roi_mode=="free":
                    self.roi_start=event.position()
                    self.roi_end=event.position()
                    self.update()
                else:
                    p=self.image_at(event.position())
                    self.add_roi(fixed_roi(p.x(),p.y(),self.roi_width,self.roi_height,
                                            self.roi_angle,self.roi_mode,self.reader.info))
            except ValueError as exc:
                self.error.emit(str(exc))
            event.accept()
            return
        if event.button()==self.pan_button:
            self._drag=event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def leaveEvent(self,event):
        self.roi_hover=None
        if self._roi_move is None:self.unsetCursor()
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self,event):
        if self._space_drag and self._drag is not None:
            delta=event.position()-self._drag
            self._drag=event.position()
            self.center-=self.inverse_vector(delta/self.zoom)
            self.refresh();return
        if self._space_pan:return
        if self._roi_transform is not None:
            self.roi_hover=event.position();self.update();return
        if self._roi_copy is not None:
            self.roi_hover=event.position();self.update();return
        if self._roi_move is not None:
            self.roi_hover=event.position()
            self.update()
            return
        if self.roi_start is not None:
            self.roi_end=event.position()
            self.update()
            return
        if self._drag is not None:
            delta=event.position()-self._drag
            self._drag=event.position()
            self.center-=self.inverse_vector(delta/self.zoom)
            self.refresh()
        elif self.reader is not None and self.roi_mode in ("pixels","micrometres","free","move"):
            self.roi_hover=event.position()
            i=self.roi_at(self.roi_hover)
            if i>=0:
                r=self.rois[i]
                self.setCursor(Qt.CursorShape.ForbiddenCursor if r.legacy_source or r.export_count else Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.CrossCursor if self.roi_mode!="move" else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self._space_drag:
            self._space_drag=False;self._drag=None
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space_pan else Qt.CursorShape.ArrowCursor)
            event.accept();return
        if event.button()==Qt.MouseButton.LeftButton and self._roi_transform is not None:
            self.finish_transform(event.position());event.accept();return
        if event.button()==Qt.MouseButton.LeftButton and self._roi_move is not None:
            self.finish_roi_move(event.position())
            event.accept();return
        if event.button()==Qt.MouseButton.LeftButton and self.roi_start is not None:
            start=self.roi_start
            self.roi_start=self.roi_end=None
            try:
                self.add_roi(self.roi_from_drag(start,event.position()))
            except ValueError as exc:
                self.error.emit(str(exc))
            self.update()
            event.accept()
            return
        if event.button()==self.pan_button:
            self._drag=None
            self.unsetCursor()


class Navigator(QWidget):
    """Unrotated overview, with exact viewport polygon in source coordinates."""
    def __init__(self,canvas):
        super().__init__()
        self.canvas=canvas
        self.setMinimumHeight(120)
        self.image=None
        self.note=""
        canvas.changed.connect(self.update)
        canvas.overview_ready.connect(self.accept_overview)
        canvas.rois_changed.connect(self.update)

    def rebuild(self):
        self.image=None
        self.note=""
        r=self.canvas.reader
        if r is not None:
            lv=r.info.levels[-1]
            channels=self.canvas.channels
            # No full-resolution fallback or giant decode for missing pyramids.
            nbytes=lv.width*lv.height*(1 if self.canvas.fluorescence is not None else len(channels))*np.dtype(r.info.dtype).itemsize
            if max(lv.width,lv.height)<=1024 and nbytes<=8*1024**2:
                self.note="正在读取缩略图"
                self.canvas.request_overview(Region(len(r.info.levels)-1,0,0,lv.width,lv.height))
            else:
                self.note="无足够小的金字塔层；仅显示定位框"
        self.update()

    def accept_overview(self,a,note):
        self.note=note
        if a is not None:
            h,w=a.shape[:2]
            self.image=QImage(a.data,w,h,a.strides[0],QImage.Format.Format_RGB888).copy()
        else:
            self.image=None
        self.update()

    def target(self):
        r=self.canvas.reader
        if r is None:
            return QRectF()
        lv=r.info.levels[0]
        k=min(max(1,self.width()-12)/lv.width,max(1,self.height()-30)/lv.height)
        return QRectF((self.width()-lv.width*k)/2,(self.height()-26-lv.height*k)/2,lv.width*k,lv.height*k)

    def to_nav(self,p):
        rect=self.target()
        lv=self.canvas.reader.info.levels[0]
        return QPointF(rect.x()+p.x()*rect.width()/lv.width,rect.y()+p.y()*rect.height()/lv.height)

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.fillRect(self.rect(),QColor("#202933"))
            if self.canvas.reader is None:
                return
            target=self.target()
            if self.image is not None:
                p.drawImage(target,self.image)
            else:
                p.fillRect(target,QColor("#455361"))
            c=self.canvas
            points=[self.to_nav(c.image_at(QPointF(x,y))) for x,y in
                    ((0,0),(c.width(),0),(c.width(),c.height()),(0,c.height()))]
            p.save()
            p.setClipRect(target)
            for roi in c.rois+c.history_preview:
                p.setPen(QPen(QColor("#4d95ff" if roi.legacy_source else group_color(roi.group)),1))
                p.drawPolygon(QPolygonF([self.to_nav(QPointF(x,y)) for x,y in roi.corners()]))
            p.setPen(QPen(QColor("#ffd65a"),2))
            p.drawPolygon(QPolygonF(points))
            p.restore()
            p.setPen(QColor("#dde4ee"))
            p.drawText(QRectF(4,self.height()-23,self.width()-8,20),
                       Qt.AlignmentFlag.AlignCenter,self.note or "点击定位 · 原始方向")
        finally:
            p.end()

    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton or self.canvas.reader is None:
            return
        rect=self.target()
        if not rect.contains(event.position()):
            return
        lv=self.canvas.reader.info.levels[0]
        self.canvas.center=QPointF((event.position().x()-rect.x())/rect.width()*lv.width,
                                    (event.position().y()-rect.y())/rect.height()*lv.height)
        self.canvas.refresh()


class HistogramView(QWidget):
    window_dragged=Signal(str,float)
    drag_finished=Signal()
    def __init__(self):
        super().__init__()
        self.data=None
        self.window=None
        self._drag_handle=None
        self._drag_extent=None
        self.setMinimumHeight(115)
        self.setToolTip("采样后拖动青色下限或橙色上限；仅调整显示")
        self.setMouseTracking(True)

    def set_window(self,low,high):
        self.window=(float(low),float(high))
        self.update()

    def extent(self):
        if self._drag_extent is not None:return self._drag_extent
        if not self.data:return None
        a,b=float(self.data["edges"][0]),float(self.data["edges"][-1])
        if self.window:a,b=min(a,self.window[0]),max(b,self.window[1])
        return a,b

    def x_at(self,value):
        a,b=self.extent()
        return 8+(value-a)/max(b-a,1e-20)*max(1,self.width()-16)

    def value_at(self,x):
        a,b=self.extent()
        return a+max(0.,min(1.,(x-8)/max(1,self.width()-16)))*(b-a)

    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton or not self.data or not self.window:return
        self._drag_extent=self.extent()
        self._drag_handle=min(("low","high"),key=lambda n:abs(event.position().x()-self.x_at(self.window[0 if n=="low" else 1])))
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.window_dragged.emit(self._drag_handle,self.value_at(event.position().x()))
        event.accept()

    def mouseMoveEvent(self,event):
        if self._drag_handle:
            self.window_dragged.emit(self._drag_handle,self.value_at(event.position().x()))
            event.accept()

    def mouseReleaseEvent(self,event):
        if self._drag_handle and event.button()==Qt.MouseButton.LeftButton:
            self.window_dragged.emit(self._drag_handle,self.value_at(event.position().x()))
            self._drag_handle=None
            self._drag_extent=None
            self.unsetCursor()
            self.drag_finished.emit()
            self.update()
            event.accept()

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            p.fillRect(self.rect(),QColor("#17212b"))
            if not self.data:
                p.setPen(QColor("#ccd7df"))
                p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"点击采样直方图")
                return
            counts=self.data["counts"]
            peak=max(1,max(counts))
            edges=self.data["edges"]
            for i,count in enumerate(counts):
                h=count/peak*(self.height()-35)
                x=self.x_at(edges[i]);right=self.x_at(edges[i+1])
                p.fillRect(QRectF(x,self.height()-22-h,max(.5,right-x),h),QColor("#65a6df"))
            if self.window:
                for value,color,label in zip(self.window,("#54ded3","#f4b465"),("L","H")):
                    x=self.x_at(value)
                    p.setPen(QPen(QColor(color),2))
                    p.drawLine(QPointF(x,14),QPointF(x,self.height()-22))
                    p.fillRect(QRectF(x-3,3,6,9),QColor(color))
            a,b=self.extent()
            p.setPen(QColor("#ccd7df"))
            p.drawText(8,self.height()-4,f"{a:.5g}")
            p.drawText(QRectF(8,self.height()-17,self.width()-16,16),Qt.AlignmentFlag.AlignRight,f"{b:.5g}")
        finally:
            p.end()


class FluorescencePanel(QWidget):
    """Explicit fluorescence display mode; original arrays never modified."""
    changed=Signal(object)
    sample_requested=Signal(int)
    brighten_requested=Signal()
    source_display_requested=Signal()
    aliases_requested=Signal()

    def __init__(self,parent=None):
        super().__init__(parent)
        self.styles=()
        self.rows=[]
        self.layout=QVBoxLayout(self)
        self.mode=QCheckBox("启用荧光 Merge 模式")
        self.mode.toggled.connect(self.emit_styles)
        self.layout.addWidget(self.mode)
        self.compare=QCheckBox("对比：默认强度窗口")
        self.compare.setToolTip("暂时显示默认上下限和Gamma，保持通道颜色；取消恢复调色")
        self.compare.toggled.connect(self.emit_styles)
        self.layout.addWidget(self.compare)
        self.lock=QCheckBox("锁定当前调色参数")
        self.lock.setToolTip("防止误调；解锁后可继续编辑，不改变原始数据")
        self.lock.toggled.connect(self.emit_styles)
        self.layout.addWidget(self.lock)
        self.note=QLabel("颜色仅用于显示；默认使用原始数据类型范围。")
        self.note.setWordWrap(True)
        self.layout.addWidget(self.note)
        self.row_widget=QWidget()
        self.row_layout=QVBoxLayout(self.row_widget)
        self.layout.addWidget(self.row_widget)
        visibility=QHBoxLayout()
        self.show_all=QPushButton("全部显示")
        self.hide_all=QPushButton("全部隐藏")
        self.show_all.clicked.connect(lambda:self.set_all_visible(True))
        self.hide_all.clicked.connect(lambda:self.set_all_visible(False))
        visibility.addWidget(self.show_all);visibility.addWidget(self.hide_all)
        self.layout.addLayout(visibility)
        alias=QPushButton("通道显示 / 导出名称…")
        alias.clicked.connect(self.aliases_requested.emit)
        self.layout.addWidget(alias)
        self.window_channel=QComboBox()
        self.window_channel.currentIndexChanged.connect(self.load_window)
        self.layout.addWidget(QLabel("通道显示窗口（原始强度单位）"))
        self.layout.addWidget(self.window_channel)
        form=QFormLayout()
        self.low=QLineEdit()
        self.high=QLineEdit()
        self.gamma=QLineEdit()
        self.window_sliders={}
        self._window_bounds=(0.,1.)
        self._preview_timer=QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(140)
        self._preview_timer.timeout.connect(self.apply_slider_window)
        for name,title,widget in (("low","下限",self.low),("high","上限",self.high),("gamma","Gamma",self.gamma)):
            row=QHBoxLayout()
            slider=QSlider(Qt.Orientation.Horizontal)
            slider.setRange(10,500) if name=="gamma" else slider.setRange(0,10000)
            slider.setMinimumWidth(60)
            slider.setToolTip("拖动预览；右侧可输入精确数值")
            widget.setMaximumWidth(92)
            row.addWidget(slider,1);row.addWidget(widget)
            self.window_sliders[name]=slider
            slider.valueChanged.connect(lambda value,n=name:self.window_slider_changed(n,value))
            slider.sliderReleased.connect(self.apply_slider_window)
            widget.returnPressed.connect(self.apply_window)
            form.addRow(title,row)
        self.layout.addLayout(form)
        self.apply_button=QPushButton("应用窗口 / Gamma")
        self.apply_button.clicked.connect(self.apply_window)
        self.layout.addWidget(self.apply_button)
        self.histogram=HistogramView()
        self.histogram.window_dragged.connect(self.histogram_changed)
        self.histogram.drag_finished.connect(self.apply_slider_window)
        self.layout.addWidget(self.histogram)
        self.sample_note=QLabel("固定网格采样；非全图统计。")
        self.sample_note.setWordWrap(True)
        self.layout.addWidget(self.sample_note)
        self.clip_note=QLabel("显示截断提示：采样后可查看")
        self.clip_note.setWordWrap(True)
        self.layout.addWidget(self.clip_note)
        self.auto_pending=False
        buttons=QHBoxLayout()
        sample=QPushButton("采样直方图")
        sample.clicked.connect(lambda:self.request_sample(False))
        self.auto_button=QPushButton("自动拉伸")
        self.auto_button.clicked.connect(lambda:self.request_sample(True))
        buttons.addWidget(sample)
        buttons.addWidget(self.auto_button)
        self.layout.addLayout(buttons)
        self.brighten_all=QPushButton("全部通道自动提亮")
        self.brighten_all.setToolTip("按固定网格采样调整显示；保留原始像素，不用于定量")
        self.brighten_all.clicked.connect(self.brighten_requested.emit)
        self.layout.addWidget(self.brighten_all)
        self.source_display=QPushButton("恢复 VSI 保存的显示参数")
        self.source_display.clicked.connect(self.source_display_requested.emit)
        self.source_display.setEnabled(False)
        self.layout.addWidget(self.source_display)
        self.reset_window_button=QPushButton("重置当前通道窗口 / Gamma")
        self.reset_window_button.clicked.connect(self.reset_window)
        self.layout.addWidget(self.reset_window_button)
        self.reset=QPushButton("恢复默认通道颜色")
        self.reset.clicked.connect(self.reset_colors)
        self.layout.addWidget(self.reset)
        self.layout.addStretch()
        self.names=()
        self.dtype="uint8"
        self.setEnabled(False)
        self.update_editability()

    def configure(self,names,dtype,allowed=True):
        self._preview_timer.stop()
        self.source_styles=None
        self.auto_pending=False
        for widget in (self.compare,self.lock):
            old=widget.blockSignals(True);widget.setChecked(False);widget.blockSignals(old)
        self.mode.blockSignals(True)
        self.mode.setChecked(False)
        self.mode.blockSignals(False)
        self.names=tuple(names)
        self.dtype=dtype
        self.styles=default_styles(self.names,dtype)
        self.window_channel.blockSignals(True)
        self.window_channel.clear()
        self.window_channel.addItems(list(self.names))
        self.window_channel.blockSignals(False)
        self.load_window()
        while self.row_layout.count():
            item=self.row_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.rows=[]
        for i,name in enumerate(self.names):
            row=QWidget()
            line=QHBoxLayout(row)
            line.setContentsMargins(0,0,0,0)
            enabled=QCheckBox(name)
            enabled.setChecked(self.styles[i].enabled)
            enabled.setToolTip(name)
            enabled.toggled.connect(lambda checked,index=i:self.set_visible(index,checked))
            color=QPushButton()
            color.setFixedWidth(35)
            color.clicked.connect(lambda checked=False,index=i:self.pick_color(index))
            solo=QPushButton("单显")
            solo.clicked.connect(lambda checked=False,index=i:self.solo(index))
            line.addWidget(enabled,1)
            line.addWidget(color)
            line.addWidget(solo)
            self.row_layout.addWidget(row)
            self.rows.append((enabled,color))
            self.update_color(i)
        self.setEnabled(bool(allowed and self.names))
        self.source_display.setEnabled(False)
        self.note.setText("颜色仅用于显示；默认使用原始数据类型范围。" if allowed else "该文件为解码RGB/RGBA；请使用原始多通道读取后端。")
        self.update_editability()

    def update_editability(self,*args):
        locked=self.lock.isChecked() or self.compare.isChecked()
        if locked:
            # A just-moved slider may still be waiting for the coalescing timer.
            # Commit its validated values before freezing or showing comparison.
            if self._preview_timer.isActive():
                self._preview_timer.stop()
                i=self.window_channel.currentIndex()
                if 0<=i<len(self.styles):
                    try:
                        s=replace(self.styles[i],low=float(self.low.text()),high=float(self.high.text()),gamma=float(self.gamma.text()))
                        self.styles=tuple(s if j==i else v for j,v in enumerate(self.styles))
                    except (ValueError,OverflowError):
                        self.sample_note.setText("无效待应用窗口；保留最近有效参数。")
            self.auto_pending=False
        for widget in (self.row_widget,self.show_all,self.hide_all,self.low,self.high,self.gamma,self.apply_button,self.histogram,self.auto_button,self.brighten_all,self.reset_window_button,self.reset,*self.window_sliders.values()):
            widget.setEnabled(not locked)
        if hasattr(self,'source_display'):
            self.source_display.setEnabled(not locked and bool(getattr(self,'source_styles',None)))
        self.mode.setEnabled(not self.lock.isChecked() and not self.compare.isChecked())
        self.lock.setEnabled(not self.compare.isChecked() and (self.mode.isChecked() or self.lock.isChecked()))
        self.compare.setEnabled(self.mode.isChecked())
        if locked and self.styles:
            index=self.window_channel.currentIndex()
            if 0<=index<len(self.styles):
                s=self.styles[index]
                for widget,value in ((self.low,s.low),(self.high,s.high),(self.gamma,s.gamma)):
                    widget.setText(f"{value:.12g}")
                self.sync_window_sliders()

    def set_aliases(self,aliases):
        if len(aliases)!=len(self.names):raise ValueError("通道名称数量不一致")
        for i,(check,_) in enumerate(self.rows):
            check.setText(aliases[i]);check.setToolTip(f"原始通道 C{i+1:02d} · {self.names[i]}")
        for i,alias in enumerate(aliases):self.window_channel.setItemText(i,alias)

    def update_clip_note(self):
        data=self.histogram.data
        if not data or not self.histogram.window:
            self.clip_note.setText("显示截断提示：采样后可查看");return
        high=self.histogram.window[1]
        edges=data['edges'];counts=data['counts'];total=max(1,sum(counts))
        # Histogram-bin bounds, not exact sensor saturation or full-slide statistics.
        certain=sum(n for i,n in enumerate(counts) if edges[i]>=high)
        possible=sum(n for i,n in enumerate(counts) if edges[i+1]>=high)
        self.clip_note.setText(f"采样像素达到已设置显示上限：{certain/total:.1%}–{possible/total:.1%}（分箱估计；非采集饱和率）")

    def histogram_changed(self,name,value):
        if self.lock.isChecked() or self.compare.isChecked():return
        index=self.window_channel.currentIndex()
        if not 0<=index<len(self.styles):return
        self.auto_pending=False
        try:
            lo,hi=float(self.low.text()),float(self.high.text())
            if not all(math.isfinite(v) for v in (lo,hi,value)):return
        except ValueError:return
        step=max(abs(hi-lo)*1e-6,1e-9)
        if name=="low":lo=min(value,hi-step)
        else:hi=max(value,lo+step)
        self.low.setText(f"{lo:.12g}");self.high.setText(f"{hi:.12g}")
        self.histogram.set_window(lo,hi)
        self.update_clip_note()
        a,b=self._window_bounds
        if lo<a or hi>b:self._window_bounds=(min(a,lo),max(b,hi))
        a,b=self._window_bounds
        for key,v in (("low",lo),("high",hi)):
            slider=self.window_sliders[key]
            old=slider.blockSignals(True);slider.setValue(round(10000*(v-a)/(b-a)));slider.blockSignals(old)
        if not self._preview_timer.isActive():self._preview_timer.start()

    def set_all_visible(self,visible):
        if self.lock.isChecked() or self.compare.isChecked():return
        self.styles=tuple(replace(s,enabled=visible) for s in self.styles)
        for check,_ in self.rows:
            old=check.blockSignals(True);check.setChecked(visible);check.blockSignals(old)
        self.emit_styles()

    def load_window(self,*args):
        self._preview_timer.stop()
        index=self.window_channel.currentIndex()
        self.auto_pending=False
        self.histogram.data=None
        self.update_clip_note()
        self.histogram._drag_handle=None
        self.histogram._drag_extent=None
        self.histogram.update()
        self.sample_note.setText("固定网格采样；非全图统计。")
        if 0<=index<len(self.styles):
            style=self.styles[index]
            for widget,value in ((self.low,style.low),(self.high,style.high),(self.gamma,style.gamma)):
                widget.setText(f"{value:.12g}")
            self.sync_window_sliders()

    def sync_window_sliders(self,*,rescale=True):
        index=self.window_channel.currentIndex()
        if not 0<=index<len(self.styles):
            return
        s=self.styles[index]
        if rescale:
            d=default_styles(self.names,self.dtype)[index]
            self._window_bounds=(min(d.low,s.low),max(d.high,s.high))
        self.histogram.set_window(s.low,s.high)
        self.update_clip_note()
        lo,hi=self._window_bounds
        values={"low":round(10000*((s.low-lo)/(hi-lo))),
                "high":round(10000*((s.high-lo)/(hi-lo))),
                "gamma":round(100*min(5.,max(.1,s.gamma)))}
        for name,slider in self.window_sliders.items():
            old=slider.blockSignals(True)
            slider.setValue(max(slider.minimum(),min(slider.maximum(),values[name])))
            slider.blockSignals(old)

    def window_slider_changed(self,name,value):
        index=self.window_channel.currentIndex()
        if not 0<=index<len(self.styles):
            return
        self.auto_pending=False
        lo,hi=self._window_bounds
        if name=="gamma":
            self.gamma.setText(f"{value/100:.2f}")
        else:
            # Respect the other exact numeric endpoint; never cross the window.
            step=(hi-lo)/10000
            v=lo+(hi-lo)*value/10000
            try:
                other=float(self.high.text() if name=="low" else self.low.text())
                if not math.isfinite(other):raise ValueError("nonfinite")
            except (ValueError,OverflowError):
                other=self.styles[index].high if name=="low" else self.styles[index].low
                (self.high if name=="low" else self.low).setText(f"{other:.12g}")
            if (name=="low" and v>=other) or (name=="high" and v<=other):
                v=max(lo,other-step) if name=="low" else min(hi,other+step)
                if (name=="low" and v>=other) or (name=="high" and v<=other):
                    self.sync_window_sliders(rescale=False)
                    return
                slider=self.window_sliders[name]
                old=slider.blockSignals(True)
                slider.setValue(round(10000*((v-lo)/(hi-lo))))
                slider.blockSignals(old)
            (self.low if name=="low" else self.high).setText(f"{v:.12g}")
        try:self.histogram.set_window(float(self.low.text()),float(self.high.text()))
        except ValueError:pass
        # Coalesce rapidly changing controls; never enqueue per-mouse-event reads.
        if not self._preview_timer.isActive():
            self._preview_timer.start()

    def apply_slider_window(self):
        self._preview_timer.stop()
        self._apply_window(rescale=False)

    def set_window(self,index,low,high,gamma):
        from dataclasses import replace
        self.styles=tuple(replace(s,low=float(low),high=float(high),gamma=float(gamma)) if j==index else s for j,s in enumerate(self.styles))
        self.emit_styles()

    def apply_window(self):
        self._preview_timer.stop()
        self._apply_window(rescale=True)

    def _apply_window(self,*,rescale):
        if self.lock.isChecked() or self.compare.isChecked():return
        index=self.window_channel.currentIndex()
        if index<0:
            return
        try:
            self.set_window(index,self.low.text(),self.high.text(),self.gamma.text())
            self.sync_window_sliders(rescale=rescale)
        except (ValueError,OverflowError):
            self.sample_note.setText("无效参数：上限必须大于下限，Gamma必须为有限正数。")

    def reset_window(self):
        index=self.window_channel.currentIndex()
        if index<0:
            return
        s=default_styles(self.names,self.dtype)[index]
        self.set_window(index,s.low,s.high,s.gamma)
        self.load_window()

    def request_sample(self,auto):
        index=self.window_channel.currentIndex()
        if index>=0:
            self.auto_pending=auto
            self.sample_note.setText("正在采样原始强度…")
            self.sample_requested.emit(index)

    def receive_sample(self,index,data,error):
        if index!=self.window_channel.currentIndex():
            return
        auto=self.auto_pending
        self.auto_pending=False
        if error or data is None:
            self.sample_note.setText(error or "采样失败")
            return
        self.histogram.data=data
        self.histogram.update()
        self.update_clip_note()
        self.sample_note.setText(f"Level {data['level']} · {data['n']:,} 有限像素 · P1–P99：{data['low']:.6g}–{data['high']:.6g}")
        if auto and not self.lock.isChecked() and not self.compare.isChecked() and data["high"]>data["low"]:
            self.set_window(index,data["low"],data["high"],self.styles[index].gamma)
            self.low.setText(f"{data['low']:.12g}")
            self.high.setText(f"{data['high']:.12g}")
            self.sync_window_sliders()
        elif auto:
            self.sample_note.setText("采样强度恒定；保持原窗口。")

    def restore_styles(self,styles,enabled):
        self.styles=tuple(styles)
        for i,(check,_) in enumerate(self.rows):
            check.blockSignals(True)
            check.setChecked(self.styles[i].enabled)
            check.blockSignals(False)
            self.update_color(i)
        self.mode.blockSignals(True)
        self.mode.setChecked(enabled)
        self.mode.blockSignals(False)
        self.load_window()
        self.emit_styles()

    def emit_styles(self,*args):
        self.update_editability()
        styles=self.styles
        if self.compare.isChecked() and self.mode.isChecked():
            defaults=default_styles(self.names,self.dtype)
            styles=tuple(replace(s,low=d.low,high=d.high,gamma=1.) for s,d in zip(styles,defaults))
        self.changed.emit(styles if self.mode.isChecked() else None)

    def update_color(self,index):
        color="#%02x%02x%02x"%self.styles[index].color
        self.rows[index][1].setStyleSheet("background-color: "+color+";")
        self.rows[index][1].setToolTip(color)

    def set_visible(self,index,visible):
        from dataclasses import replace
        self.styles=tuple(replace(s,enabled=bool(visible)) if j==index else s for j,s in enumerate(self.styles))
        self.emit_styles()

    def set_color(self,index,color):
        from dataclasses import replace
        self.styles=tuple(replace(s,color=tuple(color)) if j==index else s for j,s in enumerate(self.styles))
        self.update_color(index)
        self.emit_styles()

    def pick_color(self,index):
        c=QColorDialog.getColor(QColor(*self.styles[index].color),self,"荧光伪彩色")
        if c.isValid():
            self.set_color(index,(c.red(),c.green(),c.blue()))

    def solo(self,index):
        from dataclasses import replace
        self.styles=tuple(replace(s,enabled=j==index) for j,s in enumerate(self.styles))
        for j,(check,_) in enumerate(self.rows):
            check.blockSignals(True)
            check.setChecked(j==index)
            check.blockSignals(False)
        self.emit_styles()

    def reset_colors(self):
        from dataclasses import replace
        defaults=default_styles(self.names,self.dtype)
        self.styles=tuple(replace(s,color=d.color) for s,d in zip(self.styles,defaults))
        for i in range(len(self.styles)):
            self.update_color(i)
        self.emit_styles()


class BrightfieldPanel(QWidget):
    changed=Signal(object)
    FIELDS=(("brightness","亮度",-1.,1.),("contrast","对比度",0.,3.),
            ("saturation","饱和度",0.,3.),("hue","色相（°）",-180.,180.),
            ("temperature","冷暖",-1.,1.),("tint","绿/品红",-1.,1.),
            ("gamma","Gamma",.1,5.))
    def __init__(self):
        super().__init__()
        layout=QVBoxLayout(self)
        self.mode=QCheckBox("启用明场调色")
        self.mode.toggled.connect(self.apply)
        layout.addWidget(self.mode)
        form=QFormLayout()
        self.controls={}
        self.sliders={}
        self._preview_timer=QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(140)
        self._preview_timer.timeout.connect(self.apply)
        for name,title,lo,hi in self.FIELDS:
            box=QDoubleSpinBox()
            box.setRange(lo,hi)
            box.setDecimals(2)
            box.setSingleStep(.05 if name!="hue" else 5)
            self.controls[name]=box
            slider=QSlider(Qt.Orientation.Horizontal)
            slider.setRange(round(lo*100),round(hi*100))
            slider.setSingleStep(5 if name!="hue" else 100)
            slider.setMinimumWidth(60)
            slider.setToolTip("拖动预览；右侧可输入精确数值")
            box.setMaximumWidth(88)
            self.sliders[name]=slider
            row=QHBoxLayout()
            row.addWidget(slider,1);row.addWidget(box)
            form.addRow(title,row)
            slider.valueChanged.connect(lambda value,n=name:self.controls[n].setValue(value/100))
            slider.sliderReleased.connect(self.apply)
            box.valueChanged.connect(lambda value,n=name:self.control_changed(n,value))
        layout.addLayout(form)
        apply=QPushButton("应用")
        apply.clicked.connect(self.apply)
        layout.addWidget(apply)
        reset=QPushButton("复位")
        reset.clicked.connect(lambda:self.restore(BrightfieldStyle(),False))
        layout.addWidget(reset)
        note=QLabel("仅RGB显示；非染色归一化或定量校准。")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        self.restore(BrightfieldStyle(),False)
        self.setEnabled(False)

    def style(self):
        return BrightfieldStyle(**{name:box.value() for name,box in self.controls.items()})

    def control_changed(self,name,value):
        slider=self.sliders[name]
        old=slider.blockSignals(True)
        slider.setValue(round(value*100))
        slider.blockSignals(old)
        if not self._preview_timer.isActive():
            self._preview_timer.start()

    def restore(self,style,enabled,emit=True):
        self._preview_timer.stop()
        self.mode.blockSignals(True)
        self.mode.setChecked(enabled)
        self.mode.blockSignals(False)
        for name,box in self.controls.items():
            old=box.blockSignals(True)
            box.setValue(getattr(style,name))
            box.blockSignals(old)
            slider=self.sliders[name]
            old=slider.blockSignals(True)
            slider.setValue(round(box.value()*100))
            slider.blockSignals(old)
        if emit:
            self.apply()

    def apply(self,*args):
        self._preview_timer.stop()
        self.changed.emit(self.style() if self.mode.isChecked() else None)


class ROIPanel(QWidget):
    """Source-coordinate rectangle management and export."""
    export_requested=Signal()
    batch_requested=Signal()
    measure_csv_requested=Signal()
    history_import=Signal()
    olyvia_refresh=Signal()
    saiviewer_refresh=Signal()
    saiviewer_write=Signal()
    history_accept=Signal()
    history_cancel=Signal()
    history_ack=Signal()
    def __init__(self,canvas):
        super().__init__()
        self.canvas=canvas
        layout=QVBoxLayout(self)
        self.mode=QComboBox()
        for label,mode in (("浏览 / 平移","pan"),("自由矩形（拖动）","free"),
                           ("固定像素尺寸（点击中心）","pixels"),("固定物理尺寸（点击中心）","micrometres"),
                           ("测量直线（点击两点）","measure-line"),("测量多边形（右键或Enter结束）","measure-polygon"),("移动已有ROI（拖动）","move")):
            self.mode.addItem(label,mode)
        layout.addWidget(self.mode)
        self.fixed_parameters=QWidget()
        form=QFormLayout(self.fixed_parameters)
        form.setContentsMargins(0,0,0,0)
        self.width_box=QDoubleSpinBox()
        self.height_box=QDoubleSpinBox()
        self.angle_box=QDoubleSpinBox()
        for box in (self.width_box,self.height_box):
            box.setDecimals(3)
            box.setRange(.001,1000000)
            box.setValue(512)
        self.angle_box.setRange(-180,180)
        self.angle_box.setDecimals(2)
        self.angle_box.setSuffix("°")
        form.addRow("宽度",self.width_box)
        form.addRow("高度",self.height_box)
        self.size_preset=QComboBox()
        self.size_preset.addItem("常用方形尺寸…",None)
        self.size_preset.activated.connect(self.apply_size_preset)
        form.insertRow(0,"快捷尺寸",self.size_preset)
        self.roi_angle_slider=QSlider(Qt.Orientation.Horizontal)
        self.roi_angle_slider.setRange(-1800,1800)
        self.roi_angle_slider.setSingleStep(10)
        self.roi_angle_slider.valueChanged.connect(lambda n:self.angle_box.setValue(n/10))
        self.angle_box.valueChanged.connect(self.sync_roi_angle)
        angle_row=QHBoxLayout()
        angle_row.addWidget(self.roi_angle_slider,1)
        self.angle_box.setMaximumWidth(82)
        angle_row.addWidget(self.angle_box)
        form.addRow("原图方向",angle_row)
        layout.addWidget(self.fixed_parameters)
        self.note=QLabel("自由框选随当前视野方向；固定框按原图角度。")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.new_group=QLineEdit()
        self.new_group.setMaxLength(80)
        self.new_group.setPlaceholderText("手动输入组别，或选择本切片已有组别")
        self.group_model=QStringListModel(self)
        self.group_completer=QCompleter(self.group_model,self)
        self.group_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.new_group.setCompleter(self.group_completer)
        self.new_group.textChanged.connect(lambda text:setattr(canvas,"next_group",text.strip()))
        self.group_label=QLabel("新ROI / 测量的组别（可留空）")
        layout.addWidget(self.group_label)
        layout.addWidget(self.new_group)
        self.group_pick=QComboBox()
        self.group_pick.currentIndexChanged.connect(self.choose_existing_group)
        layout.addWidget(self.group_pick)
        self.allow_once=QCheckBox("仅下一次允许重叠（慎用）")
        self.allow_once.toggled.connect(lambda checked:setattr(canvas,"allow_overlap_once",checked))
        layout.addWidget(self.allow_once)
        self.archive_note=QLabel("已打开文件的ROI自动保存至本机")
        self.archive_note.setWordWrap(True)
        layout.addWidget(self.archive_note)
        self.history_note=QLabel("历史标注状态未知")
        self.history_note.setWordWrap(True)
        self.history_note.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.history_note)
        history=QPushButton("导入历史标注（XML / GeoJSON）…")
        history.clicked.connect(self.history_import.emit)
        layout.addWidget(history)
        self.olyvia_button=QPushButton("导入 / 刷新 OlyVIA 标注")
        self.olyvia_button.setToolTip("先在 OlyVIA 保存标记，再读取当前 VSI 组织层；旧保护区不会自动删除")
        self.olyvia_button.clicked.connect(self.olyvia_refresh.emit)
        self.olyvia_button.setEnabled(False)
        layout.addWidget(self.olyvia_button)
        self.saiviewer_button=QPushButton("查看 / 手动刷新 SaiViewer ROI")
        self.saiviewer_button.setToolTip("已自动监视当前切片的 SaiViewer sidecar；此按钮可立即预览并导入")
        self.saiviewer_button.clicked.connect(self.saiviewer_refresh.emit)
        layout.addWidget(self.saiviewer_button)
        self.saiviewer_write_button=QPushButton("立即同步 SaiViewer ROI")
        self.saiviewer_write_button.setToolTip("新 ROI 会自动排队同步；此按钮可手动立即同步，SaiViewer 运行时会等待退出")
        self.saiviewer_write_button.clicked.connect(self.saiviewer_write.emit)
        layout.addWidget(self.saiviewer_write_button)
        self.preview_controls=QWidget()
        preview_layout=QVBoxLayout(self.preview_controls)
        preview_layout.setContentsMargins(0,0,0,0)
        self.history_pick=QComboBox()
        self.history_pick.currentIndexChanged.connect(self.focus_preview)
        preview_layout.addWidget(self.history_pick)
        hr=QHBoxLayout()
        accept=QPushButton("确认导入")
        accept.clicked.connect(self.history_accept.emit)
        cancel=QPushButton("取消预览")
        cancel.clicked.connect(self.history_cancel.emit)
        hr.addWidget(accept)
        hr.addWidget(cancel)
        preview_layout.addLayout(hr)
        layout.addWidget(self.preview_controls)
        self.preview_controls.hide()
        ack=QPushButton("确认历史状态 / 继续裁剪")
        ack.clicked.connect(self.history_ack.emit)
        layout.addWidget(ack)
        self.roi_summary=QLabel("ROI：0")
        layout.addWidget(self.roi_summary)
        self.items=QListWidget()
        from PySide6.QtWidgets import QAbstractItemView
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.items.currentRowChanged.connect(self.select_roi)
        self.items.itemSelectionChanged.connect(self.sync_list_selection)
        canvas.roi_selected.connect(self.select_single_from_canvas)
        canvas.roi_multi_selected.connect(self.sync_canvas_selection)
        self.items.itemActivated.connect(lambda item:canvas.focus_roi(self.items.row(item)))
        layout.addWidget(self.items)
        self.multi_note=QLabel("Ctrl点击画布或列表多选；Shift列表连续选择")
        self.multi_note.setWordWrap(True)
        layout.addWidget(self.multi_note)
        batch_row=QHBoxLayout()
        group_button=QPushButton("批量标注…")
        group_button.clicked.connect(self.batch_edit_selected)
        batch_row.addWidget(group_button)
        select_button=QPushButton("选中未导出")
        select_button.clicked.connect(self.select_unexported)
        batch_row.addWidget(select_button)
        layout.addLayout(batch_row)
        row=QHBoxLayout()
        locate=QPushButton("定位")
        locate.clicked.connect(lambda:canvas.focus_roi(self.items.currentRow()))
        remove=QPushButton("删除")
        remove.clicked.connect(self.delete_selected)
        edit=QPushButton("标注")
        edit.clicked.connect(self.edit_selected)
        row.addWidget(locate)
        move=QPushButton("移动")
        move.setToolTip("拖动未导出的ROI；不改变尺寸和角度")
        move.clicked.connect(lambda:self.mode.setCurrentIndex(self.mode.findData("move")))
        row.addWidget(move)
        row.addWidget(edit)
        row.addWidget(remove)
        layout.addLayout(row)
        extras=QHBoxLayout()
        copy=QPushButton("复制ROI")
        copy.setToolTip("Ctrl+D：复制当前尺寸、角度和组别，点击新位置创建")
        copy.clicked.connect(canvas.arm_roi_copy)
        undo=QPushButton("撤销调整")
        undo.setToolTip("Ctrl+Z：撤销最近一次尚未导出的ROI移动或尺寸/角度调整")
        undo.clicked.connect(canvas.undo_roi_move)
        extras.addWidget(copy);extras.addWidget(undo);layout.addLayout(extras)
        self.transform_toggle=QCheckBox("解锁所选ROI尺寸 / 角度")
        self.transform_toggle.setToolTip("默认固定尺寸；勾选后拖动8个控制点或旋转柄。")
        self.transform_toggle.toggled.connect(canvas.set_transform_enabled)
        layout.addWidget(self.transform_toggle)
        self.details_toggle=QCheckBox("显示选中ROI详细信息")
        layout.addWidget(self.details_toggle)
        self.detail=QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detail)
        self.detail.hide()
        self.details_toggle.toggled.connect(self.detail.setVisible)
        export=QPushButton("导出选中ROI…")
        export.setProperty("role","primary")
        export.clicked.connect(self.export_requested.emit)
        layout.addWidget(export)
        batch=QPushButton("批量导出多个ROI…")
        batch.clicked.connect(self.batch_requested.emit)
        layout.addWidget(batch)
        metrics=QPushButton("导出ROI尺寸 / 面积 / 周长CSV…")
        metrics.clicked.connect(self.measure_csv_requested.emit)
        layout.addWidget(metrics)
        self.mode.currentIndexChanged.connect(self.apply)
        for box in (self.width_box,self.height_box,self.angle_box):
            box.valueChanged.connect(self.apply)
        canvas.rois_changed.connect(self.refresh_list)
        self.apply()

    def sync_roi_angle(self,value):
        old=self.roi_angle_slider.blockSignals(True)
        self.roi_angle_slider.setValue(round(value*10))
        self.roi_angle_slider.blockSignals(old)

    def apply_size_preset(self,index):
        value=self.size_preset.itemData(index)
        if value is not None:
            self.width_box.setValue(value)
            self.height_box.setValue(value)

    def apply(self,*args):
        mode=self.mode.currentData()
        fixed=mode in ("pixels","micrometres")
        self.fixed_parameters.setVisible(fixed)
        unit="μm" if mode=="micrometres" else "px"
        if fixed and getattr(self,"_preset_unit",None)!=unit:
            self._preset_unit=unit
            self.size_preset.clear()
            self.size_preset.addItem("常用方形尺寸…",None)
            for size in ((25,50,100,200,500,1000) if unit=="μm" else (128,256,512,1024,2048,4096)):
                self.size_preset.addItem(f"{size} × {size} {unit}",size)
        for box in (self.width_box,self.height_box):box.setSuffix(" "+unit)
        self.note.setText({"pan":"拖动平移、滚轮缩放；选择裁剪模式后再框选。","free":"拖动矩形；位置和角度对应原图。","pixels":"空白处点击创建；框内拖动移动。","micrometres":"需可信物理校准；空白处创建，框内拖动。","measure-line":"点击两点，Esc取消。","measure-polygon":"逐点点击，右键或Enter完成，Esc取消。","move":"按住未导出ROI内部拖动；松开保存，Esc取消。"}[mode])
        for box in (self.width_box,self.height_box,self.angle_box):
            box.setEnabled(fixed)
        self.canvas.configure_roi(mode,self.width_box.value(),self.height_box.value(),self.angle_box.value())

    def choose_existing_group(self,index):
        if index>0:
            self.new_group.setText(self.group_pick.itemData(index))
            self.group_pick.blockSignals(True)
            self.group_pick.setCurrentIndex(0)
            self.group_pick.blockSignals(False)

    def refresh_groups(self):
        groups=sorted({r.group for r in self.canvas.rois if r.group and not r.legacy_source},key=str.casefold)
        self.group_model.setStringList(groups)
        self.group_pick.blockSignals(True)
        self.group_pick.clear()
        self.group_pick.addItem("选择本切片已有组别…",None)
        for group in groups:self.group_pick.addItem(group,group)
        self.group_pick.setEnabled(bool(groups))
        self.group_pick.blockSignals(False)

    def reset_new_group(self):
        self.new_group.clear()
        self.canvas.next_group=""
        self.refresh_groups()

    def select_single_from_canvas(self,index):
        self.items.clearSelection()
        self.items.setCurrentRow(index)
        self.sync_list_selection()

    def sync_list_selection(self):
        self.canvas.selected_uids={self.canvas.rois[i].uid for i in (self.items.row(item) for item in self.items.selectedItems()) if 0<=i<len(self.canvas.rois)}
        if not self.canvas.selected_uids:self.select_roi(-1)
        elif not 0<=self.canvas.selected_roi<len(self.canvas.rois) or self.canvas.rois[self.canvas.selected_roi].uid not in self.canvas.selected_uids:
            self.select_roi(self.canvas.selected_indices()[0])
        self.multi_note.setText(f"已选 {len(self.canvas.selected_uids)} 个ROI · Ctrl多选 / Shift连续选择")
        self.canvas.update()

    def sync_canvas_selection(self):
        from PySide6.QtCore import QItemSelectionModel
        wanted=set(self.canvas.selected_uids)
        old=self.items.blockSignals(True)
        self.items.setCurrentRow(self.canvas.selected_roi,QItemSelectionModel.SelectionFlag.NoUpdate)
        for i,r in enumerate(self.canvas.rois):
            self.items.item(i).setSelected(r.uid in wanted)
        self.items.blockSignals(old)
        self.select_roi(self.canvas.selected_roi)
        self.sync_list_selection()

    def select_unexported(self):
        self.canvas.selected_uids={r.uid for r in self.canvas.rois if not r.legacy_source and not r.export_count}
        self.canvas.selected_roi=next((i for i,r in enumerate(self.canvas.rois) if r.uid in self.canvas.selected_uids),-1)
        self.sync_canvas_selection()

    def batch_edit_selected(self):
        indices=self.canvas.selected_indices()
        if not indices:return
        if any(self.canvas.rois[i].legacy_source or self.canvas.rois[i].export_count for i in indices):
            QMessageBox.warning(self,"批量标注","请仅选择未导出的新ROI。");return
        dialog=QDialog(self);dialog.setWindowTitle(f"批量标注 · {len(indices)} 个ROI")
        form=QFormLayout(dialog)
        change_group=QCheckBox("修改实验组");change_group.setChecked(True)
        group=QComboBox();group.setEditable(True);group.addItems([""]+self.group_model.stringList());group.lineEdit().setMaxLength(80)
        change_note=QCheckBox("修改备注")
        note=QLineEdit();note.setMaxLength(500)
        form.addRow(change_group,group);form.addRow(change_note,note)
        form.addRow(QLabel("仅修改勾选的字段；保留各ROI名称、位置及尺寸。"))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.canvas.batch_edit_rois(indices,group=group.currentText() if change_group.isChecked() else None,note=note.text() if change_note.isChecked() else None)

    def delete_selected(self):
        indices=self.canvas.selected_indices()
        if len(indices)>1:
            if any(self.canvas.rois[i].legacy_source or self.canvas.rois[i].export_count for i in indices):
                QMessageBox.warning(self,"批量删除","历史保护区和已导出ROI不可批量删除。");return
            if QMessageBox.question(self,"批量删除",f"确定删除 {len(indices)} 个未导出ROI？") == QMessageBox.StandardButton.Yes:
                self.canvas.batch_delete_rois(indices)
            return
        if not indices:return
        i=indices[0]
        if not 0<=i<len(self.canvas.rois):return
        if self.canvas.rois[i].export_count:
            QMessageBox.warning(self,"已导出ROI","已导出ROI保留原位置及来源记录，不允许删除。");return
        if self.canvas.rois[i].legacy_source:
            if QMessageBox.question(self,"删除历史保护区","删除后此区域不再参与防重复，确定删除？")!=QMessageBox.StandardButton.Yes:
                return
            self.canvas.history_reviewed=False
            self.history_note.setText("历史保护区已修改；请重新确认历史状态")
        if self.canvas.move_guard():self.canvas.delete_roi(i)

    def focus_preview(self,index):
        if 0<=index<len(self.canvas.history_preview):
            r=self.canvas.history_preview[index]
            self.canvas.center=QPointF(r.cx,r.cy)
            self.canvas.refresh()

    def show_preview(self,rois):
        self.canvas.history_preview=list(rois)
        self.preview_controls.setVisible(bool(rois))
        self.history_pick.blockSignals(True)
        self.history_pick.clear()
        self.history_pick.addItems([f"{i+1}: {r.legacy_name[:80]} ({r.width}×{r.height})" for i,r in enumerate(rois)])
        self.history_pick.blockSignals(False)
        self.focus_preview(0)
        self.canvas.update()
        self.canvas.changed.emit()

    def edit_selected(self):
        if len(self.canvas.selected_indices())>1:
            self.batch_edit_selected();return
        indices=self.canvas.selected_indices()
        if not indices:return
        index=indices[0]
        if not 0<=index<len(self.canvas.rois):return
        r=self.canvas.rois[index]
        if r.legacy_source or r.export_count:
            QMessageBox.warning(self,"标注锁定","历史保护区及已导出ROI不能修改标注。");return
        dialog=QDialog(self)
        dialog.setWindowTitle("ROI实验组标注")
        form=QFormLayout(dialog)
        group,label,note=QLineEdit(r.group),QLineEdit(r.label),QLineEdit(r.note)
        for title,widget,limit in (("组别",group,80),("名称",label,120),("备注",note,500)):
            widget.setMaxLength(limit)
            form.addRow(title,widget)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec()==QDialog.DialogCode.Accepted and self.canvas.move_guard():
            self.canvas.edit_roi(index,group.text(),label.text(),note.text())

    def select_roi(self,index):
        self.canvas.selected_roi=index
        self.canvas.update()
        if self.canvas.reader is not None and 0<=index<len(self.canvas.rois):
            r=self.canvas.rois[index]
            size=physical_size(r,self.canvas.reader.info)
            from .roi_measurements import roi_metrics
            metrics=roi_metrics(r,self.canvas.reader.info)
            self.detail.setText((f"历史原文：{r.legacy_name}\n来源：{r.legacy_source}\n" if r.legacy_source else "")+f"组别：{r.group or '未分组'} · {r.label or '未命名'}\n已导出 {r.export_count} 次\n备注：{r.note}\n中心 ({r.cx:.2f}, {r.cy:.2f}) px\n{r.width} × {r.height} px · {r.angle:g}°"+(
                f"\n{size[0]:.3f} × {size[1]:.3f} μm\n面积 {metrics['area_um2']:.3f} μm² · 周长 {metrics['perimeter_um']:.3f} μm" if size else "\n无物理校准")+("\n历史保护框几何（非原标注实际面积）" if r.legacy_source else ""))
        else:
            self.detail.clear()

    def refresh_list(self):
        self.refresh_groups()
        rows=self.canvas.rois
        new=[r for r in rows if not r.legacy_source]
        self.roi_summary.setText(f"新ROI {len(new)} · 未导出 {sum(not r.export_count for r in new)} · 历史保护 {len(rows)-len(new)}")
        self.items.blockSignals(True)
        self.items.clear()
        for i,r in enumerate(self.canvas.rois):
            item=QListWidgetItem(("历史 · " if r.legacy_source else "")+f"ROI {i+1} · {r.group or '未分组'} · {r.label or ''} · {r.width}×{r.height}"+(" ✓" if r.export_count else ""))
            item.setToolTip(f"组别颜色 {group_color(r.group)} · {r.uid}")
            self.items.addItem(item)
        from PySide6.QtCore import QItemSelectionModel
        self.items.setCurrentRow(self.canvas.selected_roi,QItemSelectionModel.SelectionFlag.NoUpdate)
        for i,r in enumerate(rows):
            self.items.item(i).setSelected(r.uid in self.canvas.selected_uids)
        if not self.canvas.selected_uids and 0<=self.canvas.selected_roi<len(rows):
            self.items.item(self.canvas.selected_roi).setSelected(True)
        self.items.blockSignals(False)
        self.select_roi(self.canvas.selected_roi)
        self.sync_list_selection()
        self.allow_once.blockSignals(True)
        self.allow_once.setChecked(self.canvas.allow_overlap_once)
        self.allow_once.blockSignals(False)


class MainWindow(QMainWindow):
    def __init__(self,settings=None):
        super().__init__()
        from . import __version__
        self.setWindowTitle("BioSlide Studio "+__version__+" · 研究预览")
        self.resize(1240,760)
        self.setStyleSheet(WORKSPACE_STYLE)
        self.canvas=SlideCanvas()
        self.setCentralWidget(self.canvas)
        self.jar=default_jar()
        self.source=""
        self.active_path=None
        self.file_options={}
        self.states={}
        self.file_paths=set()
        self.display_states={}
        self.export_aliases={}
        self.recent_color_recipes={}
        self.project_snapshots={}
        self.reviewed_export_paths=set()
        self.project_pending={}
        self.project_relinked=set()
        self._restoring_rois=False
        self._roi_archive_valid=True
        self.canvas.move_guard=self.roi_move_preflight
        self._roi_saved_raw=None
        self._measurement_source=None
        self.batch_pending={}
        self.locked_display_paths=set()
        self.batch_lock_pending=set()
        self.settings=settings if settings is not None else QSettings('BioSlideStudio','BioSlideStudio')
        self.remember_views=self.settings.value('remember_views',False,type=bool)
        from PySide6.QtCore import QStandardPaths
        from .project_recovery import Recovery
        base=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        self.recovery=Recovery(Path(base)/'BioSlideStudio'/'recovery')
        self.recovery_enabled=self.settings.value('project_recovery_enabled',True,type=bool)
        self.recovery_timer=QTimer(self)
        self.recovery_timer.setInterval(60000)
        self.recovery_timer.timeout.connect(self.autosave_project)
        self.recovery_timer.start()
        self._saiviewer_sidecar=None
        self._saiviewer_seen_stat=None
        self._saiviewer_busy=False
        self._saiviewer_blocked=False
        self._saiviewer_waiting=False
        self._saiviewer_timer=QTimer(self)
        self._saiviewer_timer.setInterval(1500)
        self._saiviewer_timer.timeout.connect(self.saiviewer_auto_sync_tick)
        self.shortcut_actions={}
        bar=QToolBar("切片浏览")
        bar.setObjectName("bioslide_browse")
        bar.setMovable(False)
        self.addToolBar(bar)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        bar.setIconSize(QSize(16,16))
        standard=QStyle.StandardPixmap
        browse_icons={"打开":standard.SP_DialogOpenButton,
                      "打开文件夹":standard.SP_DirOpenIcon,
                      "适应窗口":standard.SP_TitleBarMaxButton,
                      "方向复位":standard.SP_BrowserReload}
        for title,callback in (("打开",self.open_dialog),("打开文件夹",self.open_folder),("合成演示",self.demo),
                ("适应窗口",self.canvas.fit),("100% 像素",self.canvas.native_zoom),
                ("放大",lambda:self.zoom_center(1.25)),("缩小",lambda:self.zoom_center(.8)),
                ("水平翻转",lambda:self.canvas.toggle_flip("x")),("垂直翻转",lambda:self.canvas.toggle_flip("y")),
                ("方向复位",self.canvas.reset_orientation)):
            action=QAction(title,self)
            if title in browse_icons:action.setIcon(self.style().standardIcon(browse_icons[title]))
            action.triggered.connect(callback)
            bar.addAction(action)
            if title in DEFAULT_KEYS:
                self.shortcut_actions[title]=action
        self.save_vsi_action=QAction(self.style().standardIcon(standard.SP_DialogSaveButton),'保存 ROI',self)
        self.save_vsi_action.setShortcut(QKeySequence('Ctrl+S'))
        self.save_vsi_action.setToolTip('直接写入当前 VSI，并自动备份小型 VSI 文件和同步记录；请先在 OlyVIA 关闭此切片')
        self.save_vsi_action.setEnabled(False)
        self.save_vsi_action.triggered.connect(self.save_olyvia_current)
        bar.addAction(self.save_vsi_action)
        self.addAction(self.save_vsi_action)
        self.channel_box=QComboBox()
        self.channel_box.setMinimumWidth(145)
        self.channel_box.currentIndexChanged.connect(self.channel_changed)
        bar.addWidget(self.channel_box)
        self.angle_box=QDoubleSpinBox()
        self.angle_box.setRange(-180,180)
        self.angle_box.setDecimals(1)
        self.angle_box.setSuffix("°")
        self.angle_box.valueChanged.connect(self.canvas.set_angle)
        self.angle_box.setToolTip("精确旋转角度；也可拖动下方滑条")
        self.zoom_box=QDoubleSpinBox()
        self.zoom_box.setRange(.000001,3200)
        self.zoom_box.setDecimals(6)
        self.zoom_box.setSuffix(" %")
        self.zoom_box.setKeyboardTracking(False)
        self.zoom_box.editingFinished.connect(self.apply_zoom)
        self.zoom_box.setToolTip("精确像素缩放比例；也可拖动滑条或滚轮")
        self.addToolBarBreak()
        magbar=QToolBar("倍率控制",self)
        magbar.setObjectName("bioslide_magnification")
        magbar.setMovable(False)
        self.addToolBar(magbar)
        brand=QLabel("BioSlide Studio")
        brand.setObjectName("workspaceBrand")
        magbar.addWidget(brand)
        magbar.addSeparator()
        magbar.addWidget(QLabel("等效倍率 "))
        self.mag_box=QLineEdit()
        self.mag_box.setMaximumWidth(110)
        self.mag_box.setPlaceholderText("无倍率元数据")
        self.mag_box.setToolTip("自由输入63、63.25等数字；100%原始像素对应扫描物镜倍率。")
        self.mag_box.setEnabled(False)
        self.mag_box.editingFinished.connect(self.apply_magnification)
        magbar.addWidget(self.mag_box)
        magbar.addWidget(QLabel(" ×  "))
        self.mag_actions=[]
        for value in (2.5,5,10,20,40,80):
            a=QAction(f"{value:g}×",self)
            a.setEnabled(False)
            a.triggered.connect(lambda checked=False,n=value:self.set_magnification(n))
            self.mag_actions.append((value,a))
            magbar.addAction(a)
        self.mag_note=QLabel("仅像素缩放")
        self.mag_note.setObjectName("workspaceHint")
        magbar.addWidget(self.mag_note)
        self.files=QListWidget()
        self.files.setObjectName("slideList")
        self.files.setMinimumHeight(36)
        self.files.setUniformItemSizes(True)
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.files.itemActivated.connect(lambda item:self.open_path(item.data(Qt.ItemDataRole.UserRole)))
        left=QDockWidget("切片与导航",self)
        left.setMinimumWidth(160)
        self.left_panel=QWidget()
        rail=QVBoxLayout(self.left_panel)
        rail.setContentsMargins(6,6,6,6);rail.setSpacing(5)
        header=QHBoxLayout()
        self.slide_count=QLabel("切片  0")
        header.addWidget(self.slide_count,1)
        self.file_toggle=QPushButton("收起列表")
        self.file_toggle.setCheckable(True)
        self.file_toggle.setToolTip("只收起文件列表，保留全景导航")
        self.file_toggle.toggled.connect(self.toggle_file_list)
        header.addWidget(self.file_toggle)
        rail.addLayout(header)
        self.slide_filter=QLineEdit()
        self.slide_filter.setPlaceholderText("搜索文件名…")
        self.slide_filter.setClearButtonEnabled(True)
        self.slide_filter.textChanged.connect(self.filter_slides)
        self.slide_filter.setVisible(False)
        rail.addWidget(self.slide_filter)
        self.left_splitter=QSplitter(Qt.Orientation.Vertical)
        self.left_splitter.setChildrenCollapsible(False)
        self.left_splitter.addWidget(self.files)
        self.left_splitter.setHandleWidth(5)
        rail.addWidget(self.left_splitter,1)
        left.setWidget(self.left_panel)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea,left)
        self._left_dock=left
        self._slide_list_timer=QTimer(self)
        self._slide_list_timer.setSingleShot(True)
        self._slide_list_timer.timeout.connect(self.refresh_slide_list)
        self.files.model().rowsInserted.connect(self.schedule_slide_list_refresh)
        self.files.model().rowsRemoved.connect(self.schedule_slide_list_refresh)
        self.details=QLabel("尚未打开图像")
        self.details.setWordWrap(True)
        self.details.setMargin(12)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        dock=QDockWidget("切片信息",self)
        dock.setWidget(self.details)
        dock.setMinimumWidth(200)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,dock)
        self.fluorescence_panel=FluorescencePanel()
        self.fluorescence_panel.changed.connect(self.apply_fluorescence)
        self.fluorescence_panel.lock.toggled.connect(self.remember_display_lock)
        self.fluorescence_panel.aliases_requested.connect(self.edit_channel_aliases)
        self.fluorescence_panel.sample_requested.connect(self.canvas.request_histogram)
        self.fluorescence_panel.brighten_requested.connect(self.brighten_all_channels)
        self.fluorescence_panel.source_display_requested.connect(self.restore_vsi_display)
        self.canvas.histogram_ready.connect(self.fluorescence_panel.receive_sample)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.fluorescence_panel)
        fdock=QDockWidget("多通道荧光",self)
        fdock.setWidget(scroll)
        fdock.setMinimumWidth(230)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,fdock)
        # Metadata is an on-demand tab, not a permanent tall block.
        self.tabifyDockWidget(dock,fdock)
        self.brightfield_panel=BrightfieldPanel()
        self.brightfield_panel.changed.connect(self.apply_brightfield)
        bdock=QDockWidget("明场调色",self)
        self.brightfield_scroll=QScrollArea()
        self.brightfield_scroll.setWidgetResizable(True)
        self.brightfield_scroll.setWidget(self.brightfield_panel)
        bdock.setWidget(self.brightfield_scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,bdock)
        self.tabifyDockWidget(fdock,bdock)
        self.roi_panel=ROIPanel(self.canvas)
        self.roi_panel.export_requested.connect(self.export_roi)
        self.roi_panel.batch_requested.connect(self.export_multiple_rois)
        self.roi_panel.measure_csv_requested.connect(self.export_measurements)
        self.roi_panel.history_import.connect(self.import_history)
        self.roi_panel.olyvia_refresh.connect(self.refresh_olyvia_history)
        self.roi_panel.saiviewer_refresh.connect(self.refresh_saiviewer_history)
        self.roi_panel.saiviewer_write.connect(self.write_saiviewer_rois)
        self.roi_panel.history_accept.connect(self.confirm_history_import)
        self.roi_panel.history_cancel.connect(self.cancel_history_preview)
        self.roi_panel.history_ack.connect(self.ack_history)
        self.history_issues=[]
        self.relocation_pending=False
        self.canvas.rois_changed.connect(self.save_roi_annotations)
        self.canvas.measurements_changed.connect(self.save_measurements)
        self.canvas.roi_notice.connect(lambda msg:self.roi_panel.archive_note.setText(msg))
        rdock=QDockWidget("ROI 裁剪",self)
        # Keep long controls reachable on a 720p laptop without forcing window height.
        self.roi_scroll=QScrollArea()
        self.roi_scroll.setWidgetResizable(True)
        self.roi_scroll.setWidget(self.roi_panel)
        rdock.setWidget(self.roi_scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,rdock)
        self.tabifyDockWidget(fdock,rdock)
        fdock.raise_()
        self.navigator=Navigator(self.canvas)
        self._floating_nav=None
        nav_panel=QWidget()
        nav_layout=QVBoxLayout(nav_panel)
        self._nav_home=nav_layout
        nav_layout.setContentsMargins(0,2,0,0);nav_layout.setSpacing(4)
        nav_title=QLabel("全景导航 · 点击定位")
        nav_title.setStyleSheet("font-weight:600; color:#526477;")
        nav_layout.addWidget(nav_title)
        self.navigator.setMaximumHeight(240)
        nav_layout.addWidget(self.navigator)
        self.current_slide_summary=QLabel("当前切片：未打开")
        self.current_slide_summary.setWordWrap(True)
        self.current_slide_summary.setStyleSheet("color:#526477; background:#eef4f7; padding:6px; border-radius:4px;")
        nav_layout.addWidget(self.current_slide_summary)
        nav_layout.addStretch(1)
        self.left_splitter.addWidget(nav_panel)
        self.left_splitter.setStretchFactor(0,0)
        self.left_splitter.setStretchFactor(1,1)
        self._work_docks=(left,dock,fdock,bdock,rdock)
        for name,widget in zip(("slides","metadata","fluorescence","brightfield","roi"),self._work_docks):
            widget.setObjectName("bioslide_"+name)
        self._roi_dock=rdock
        self._fluorescence_dock=fdock
        self._brightfield_dock=bdock
        self._compact_state=None
        self._fullscreen_state=None
        self.canvas.changed.connect(self.update_status)
        self.canvas.rois_changed.connect(self.refresh_current_slide_summary)
        self.canvas.error.connect(lambda msg:self.statusBar().showMessage(msg))
        self.canvas.error.connect(lambda msg:self.roi_panel.archive_note.setText(msg) if self.canvas.roi_mode!='pan' else None)
        self.statusBar().showMessage("CPU 浏览原型 · 原始文件只读")
        self.setAcceptDrops(True)
        menu=self.menuBar().addMenu("设置")
        prefs=menu.addAction("快捷键与鼠标")
        prefs.triggered.connect(self.edit_preferences)
        self.load_preferences()
        view_menu=self.menuBar().addMenu("工作区")
        action=view_menu.addAction("简洁浏览（隐藏侧栏）")
        action.setCheckable(True);action.toggled.connect(self.set_compact_view)
        self.compact_action=action
        action=view_menu.addAction("恢复默认布局")
        action.triggered.connect(self.reset_workspace)
        view_menu.addSeparator()
        for panel in self._work_docks:view_menu.addAction(panel.toggleViewAction())
        # Direct access to the primary workflow without navigating advanced menus.
        quick=QToolBar("常用科研操作",self)
        quick.setObjectName("bioslide_quick")
        quick.setMovable(False)
        quick.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        quick.setIconSize(QSize(16,16))
        self.addToolBarBreak()
        self.addToolBar(quick)
        self.quick_modes={}
        quick_icons={"导出ROI":standard.SP_DialogSaveButton,
                     "调色":standard.SP_FileDialogDetailedView}
        for title,callback in (("浏览",lambda:self.quick_roi_mode("pan")),
                               ("框选ROI",lambda:self.quick_roi_mode("free")),
                               ("固定尺寸ROI",lambda:self.quick_roi_mode("pixels")),
                               ("移动ROI",lambda:self.quick_roi_mode("move")),
                               ("导出ROI",self.export_roi),
                               ("调色",self.show_color_panel)):
            action=quick.addAction(title);action.triggered.connect(callback)
            if title in quick_icons:action.setIcon(self.style().standardIcon(quick_icons[title]))
            if title=="导出ROI":quick.widgetForAction(action).setProperty("role","primary")
            mode={"浏览":"pan","框选ROI":"free","固定尺寸ROI":"pixels","移动ROI":"move"}.get(title)
            if mode:
                action.setCheckable(True)
                self.quick_modes[mode]=action
        self.roi_panel.mode.currentIndexChanged.connect(self.sync_quick_mode)
        self.sync_quick_mode()
        quick.addSeparator()
        quick.addWidget(QLabel("旋转"))
        self.rotation_slider=QSlider(Qt.Orientation.Horizontal)
        self.rotation_slider.setRange(-1800,1799)
        self.rotation_slider.setSingleStep(10)
        self.rotation_slider.setPageStep(150)
        self.rotation_slider.setFixedWidth(105)
        self.rotation_slider.setToolTip("拖动旋转视野；不修改原图")
        self.rotation_slider.valueChanged.connect(lambda n:self.canvas.set_angle(n/10))
        quick.addWidget(self.rotation_slider)
        self.angle_box.setMaximumWidth(78)
        quick.addWidget(self.angle_box)
        for title,delta in (("−90°",-90),("+90°",90)):
            action=quick.addAction(title)
            action.triggered.connect(lambda checked=False,d=delta:self.canvas.set_angle(self.canvas.angle+d))
        quick.addSeparator()
        quick.addWidget(QLabel("缩放"))
        self.zoom_slider=QSlider(Qt.Orientation.Horizontal)
        # Logarithmic zoom: entire supported range, with wheel and preset actions retained.
        self.zoom_slider.setRange(round(100*math.log10(ZOOM_MIN)),round(100*math.log10(ZOOM_MAX)))
        self.zoom_slider.setFixedWidth(105)
        self.zoom_slider.setToolTip("对数缩放；适合不同尺寸切片")
        self.zoom_slider.valueChanged.connect(self.apply_zoom_slider)
        quick.addWidget(self.zoom_slider)
        self.zoom_box.setMaximumWidth(100)
        quick.addWidget(self.zoom_box)
        self.rotation_slider.setEnabled(False);self.zoom_slider.setEnabled(False)
        self.resizeDocks([left,fdock],[200,300],Qt.Orientation.Horizontal)
        view_menu.addAction(quick.toggleViewAction())
        self.left_toggle=left.toggleViewAction()
        self.left_toggle.setText("切片/导航")
        self.left_toggle.setToolTip("一键显示或收起左侧栏")
        self.left_toggle.toggled.connect(left.setVisible)
        magbar.addSeparator()
        magbar.addAction(self.left_toggle)
        self.right_toggle=QAction("参数区",self)
        self.right_toggle.setCheckable(True)
        self.right_toggle.setChecked(True)
        self.right_toggle.toggled.connect(self.toggle_right_panel)
        magbar.addAction(self.right_toggle)
        magbar.addAction(self.compact_action)
        view_menu.addAction(self.right_toggle)
        for panel in (dock,fdock,bdock,rdock):
            panel.visibilityChanged.connect(self.sync_right_toggle)
        self.refresh_slide_list()
        QTimer.singleShot(0,self.initialize_rail_sizes)
        self._normal_layout=self.saveState()
        self._workspace_bars=(bar,magbar,quick)
        self.fullscreen_action=view_menu.addAction("全屏浏览（F11）")
        self.fullscreen_action.setCheckable(True)
        self.fullscreen_action.setShortcut(QKeySequence("F11"))
        self.fullscreen_action.toggled.connect(self.toggle_fullscreen_view)
        # Keep the shortcut active even when the menubar is hidden.
        self.addAction(self.fullscreen_action)
        self.exit_fullscreen_action=QAction(self)
        self.exit_fullscreen_action.setShortcut(QKeySequence("Escape"))
        self.exit_fullscreen_action.triggered.connect(lambda:self.fullscreen_action.setChecked(False))
        self.exit_fullscreen_action.setEnabled(False)
        self.addAction(self.exit_fullscreen_action)
        self.floating_nav_action=view_menu.addAction("悬浮全景导航")
        self.floating_nav_action.setCheckable(True)
        self.floating_nav_action.toggled.connect(self.toggle_floating_navigator)
        self.remember_layout_action=view_menu.addAction("记住工作区布局")
        self.remember_layout_action.setCheckable(True)
        self.remember_layout_action.setChecked(self.settings.value("workspace/remember",False,type=bool))
        self.remember_layout_action.toggled.connect(self.remember_layout_changed)
        self.slim_toolbar_action=view_menu.addAction("精简顶部工具栏")
        self.slim_toolbar_action.setCheckable(True)
        self.slim_toolbar_action.toggled.connect(self.set_slim_toolbar)
        advanced=view_menu.addMenu("浏览辅助操作")
        for title,callback in (("合成演示",self.demo),("放大",lambda:self.zoom_center(1.25)),("缩小",lambda:self.zoom_center(.8)),("水平翻转",lambda:self.canvas.toggle_flip("x")),("垂直翻转",lambda:self.canvas.toggle_flip("y")),("方向复位",self.canvas.reset_orientation)):
            advanced.addAction(title,callback)
        QTimer.singleShot(0,self.restore_workspace_preferences)
        project_menu=self.menuBar().addMenu("科研项目")
        for title,callback in (("保存项目为…",self.save_project_file),
                               ("打开项目（合并清单）…",self.open_project_file),
                               ("重新关联项目切片…",self.relink_project_file)):
            action=project_menu.addAction(title)
            action.triggered.connect(callback)
        action=project_menu.addAction("本机自动恢复快照（每60秒）")
        action.setCheckable(True);action.setChecked(self.recovery_enabled)
        action.toggled.connect(self.toggle_recovery)
        action=project_menu.addAction("打开恢复快照…")
        action.triggered.connect(self.open_recovery)
        measurement_menu=self.menuBar().addMenu("测量")
        for title,callback in (("直线距离",lambda:self.choose_measurement_mode("measure-line")),
                               ("多边形面积 / 周长",lambda:self.choose_measurement_mode("measure-polygon")),
                               ("查看 / 编辑测量记录…",self.manage_measurements),
                               ("导出自由测量CSV…",self.export_free_measurements),
                               ("显示 / 隐藏测量",self.toggle_measurements)):
            action=measurement_menu.addAction(title);action.triggered.connect(callback)
        action=project_menu.addAction("跨切片批量导出（可选）…")
        action.triggered.connect(self.export_multiple_slides)
        history_menu=self.menuBar().addMenu("标注交换")
        self.history_menu=history_menu
        history_menu.addAction(self.save_vsi_action)
        for title,callback in (("导入历史XML / GeoJSON",self.import_history),
                               ("导入 / 刷新 OlyVIA 标注",self.refresh_olyvia_history),
                               ("导入 / 刷新 SaiViewer ROI",self.refresh_saiviewer_history),
                               ("写入 SaiViewer 新 ROI（备份后追加）",self.write_saiviewer_rois),
                               ("导出 OlyVIA 可读 VSI 副本（实验）…",self.save_olyvia_copy),
                               ("导出GeoJSON（第三方交换）",self.save_geojson),
                               ("导出完整标注备份",self.save_portable),
                               ("恢复完整标注备份",self.load_portable),
                               ("SSI 本机连接测试",self.ssi_probe),
                               ("SSI 只读历史标注导入",self.ssi_import),
                               ("SSI 迁移至新MRXS副本",self.ssi_export_copy),
                               ("历史裁剪图片反向定位",self.relocate_crop)):
            action=history_menu.addAction(title)
            action.triggered.connect(callback)
        analysis_menu=self.menuBar().addMenu("科研定量")
        self.analysis_menu=analysis_menu
        for engine in ENGINES:
            action=analysis_menu.addAction("发送ROI至 "+ENGINES[engine]["name"]+"…")
            action.triggered.connect(lambda checked=False,e=engine:self.analysis_handoff(e))
        action=analysis_menu.addAction("配置本地工作站…")
        action.triggered.connect(self.configure_analysis_engines)
        action=analysis_menu.addAction("打开已有交接包至对应工作站…")
        action.triggered.connect(self.open_analysis_package)
        action=analysis_menu.addAction("读取定量结果及Mask…")
        action.triggered.connect(self.import_analysis_results)
        action=analysis_menu.addAction("查看 / 对照已载入结果…")
        action.triggered.connect(self.show_analysis_results)
        action=analysis_menu.addAction("Mask透明度…")
        action.triggered.connect(self.set_result_opacity)
        action=analysis_menu.addAction("关闭Mask叠加")
        action.triggered.connect(self.clear_result_overlay)
        self.analysis_results={}
        self.result_opacity=0.42
        action=analysis_menu.addAction("核验定量交接包…")
        action.triggered.connect(self.check_analysis_handoff)
        figure_menu=self.menuBar().addMenu("科研组图")
        action=figure_menu.addAction("生成 image-layout 矩阵工程…")
        action.triggered.connect(self.export_image_layout)
        action=figure_menu.addAction("全景 + ROI定位框 + 局部图…")
        action.triggered.connect(self.export_overview_figure)
        color_menu=self.menuBar().addMenu("调色方案")
        for title,callback in (("保存当前方案",self.export_recipe),("导入并应用方案",self.import_recipe),("最近调色方案…",self.choose_recent_recipe),
                               ("同步至列表内切片",self.sync_batch),("同步并锁定荧光参数",self.sync_and_lock_batch),("清除待同步任务",self.clear_batch)):
            action=color_menu.addAction(title)
            action.triggered.connect(callback)
        # Keep QAction wrappers alive on PySide6 6.8: temporary menuBar().actions()
        # wrappers can otherwise invalidate the associated QMenu on collection.
        self._menu_actions=list(self.menuBar().actions())

    def initialize_rail_sizes(self):
        self.resizeDocks([self._left_dock,self._fluorescence_dock],[200,300],Qt.Orientation.Horizontal)
        self.resize_slide_list()

    def schedule_slide_list_refresh(self,*args):
        if not self._slide_list_timer.isActive():self._slide_list_timer.start(0)

    def refresh_slide_list(self,*args):
        total=self.files.count()
        if total<6 and self.slide_filter.text():
            self.slide_filter.clear()
        self.slide_filter.setVisible(total>=6 and not self.file_toggle.isChecked())
        self.filter_slides(self.slide_filter.text())
        self.resize_slide_list()

    def filter_slides(self,query):
        query=query.casefold().strip()
        visible=0
        for i in range(self.files.count()):
            item=self.files.item(i)
            name=Path(str(item.data(Qt.ItemDataRole.UserRole))).name
            match=not query or query in name.casefold()
            item.setHidden(not match)
            visible+=int(match)
        self.slide_count.setText(f"切片  {visible}/{self.files.count()}" if query else f"切片  {self.files.count()}")
        self.resize_slide_list()

    def resize_slide_list(self):
        if not hasattr(self,"left_splitter") or self.left_splitter.count()<2 or self.file_toggle.isChecked():
            return
        count=sum(not self.files.item(i).isHidden() for i in range(self.files.count()))
        # For one or two files, use only a few rows; for many files allow scrolling
        # and a manually resizable divider. No file decoding or IO is performed.
        row=max(26,self.files.sizeHintForRow(0))
        wanted=min(220,max(38,count*row+8))
        available=max(200,self.left_splitter.height())
        self.left_splitter.setSizes([wanted,max(120,available-wanted)])

    def toggle_file_list(self,collapsed):
        self.files.setVisible(not collapsed)
        self.slide_filter.setVisible(not collapsed and self.files.count()>=6)
        self.file_toggle.setText("展开列表" if collapsed else "收起列表")
        if not collapsed:self.resize_slide_list()

    def refresh_current_slide_summary(self):
        if not hasattr(self,"current_slide_summary"):return
        if self.active_path is None:
            self.current_slide_summary.setText("当前切片：未打开或合成演示")
            return
        new=[r for r in self.canvas.rois if not r.legacy_source]
        done=sum(bool(r.export_count) for r in new)
        self.current_slide_summary.setText(f"当前切片\nROI {len(new)}  ·  已导出 {done}  ·  待导出 {len(new)-done}")
        for i in range(self.files.count()):
            item=self.files.item(i)
            if item.data(Qt.ItemDataRole.UserRole)==self.active_path:
                name=Path(self.active_path).name
                item.setText(f"{name}  ·  {done}/{len(new)}" if new else name)
                item.setToolTip(f"{self.active_path}\n新ROI：{len(new)}；已导出：{done}")
                break

    def sync_right_toggle(self,*args):
        if not hasattr(self,"right_toggle"):return
        shown=any(not panel.isHidden() for panel in self._work_docks[1:])
        old=self.right_toggle.blockSignals(True)
        self.right_toggle.setChecked(shown)
        self.right_toggle.blockSignals(old)

    def toggle_right_panel(self,enabled):
        if enabled:
            if self.compact_action.isChecked():
                self.compact_action.setChecked(False)
            else:
                for panel in getattr(self,"_right_previous",self._work_docks[1:]):
                    panel.show()
                self.show_color_panel()
        else:
            self._right_previous=tuple(panel for panel in self._work_docks[1:] if not panel.isHidden())
            for panel in self._work_docks[1:]:panel.hide()
        self.sync_right_toggle()

    def toggle_floating_navigator(self,enabled):
        if enabled and self._floating_nav is None:
            dialog=QDialog(self,Qt.WindowType.Tool)
            dialog.setWindowTitle("全景导航 · 点击定位")
            dialog.resize(240,210)
            layout=QVBoxLayout(dialog);layout.setContentsMargins(5,5,5,5)
            self._nav_home.removeWidget(self.navigator)
            layout.addWidget(self.navigator)
            self.navigator.setMaximumHeight(16777215)
            self.navigator.show()
            self._floating_nav=dialog
            dialog.finished.connect(self.return_floating_navigator)
            dialog.show()
        elif not enabled and self._floating_nav is not None:
            self.return_floating_navigator()

    def return_floating_navigator(self,*args):
        dialog=self._floating_nav
        if dialog is None:return
        self._floating_nav=None
        dialog.layout().removeWidget(self.navigator)
        self._nav_home.insertWidget(1,self.navigator)
        self.navigator.setMaximumHeight(240)
        self.navigator.show()
        old=self.floating_nav_action.blockSignals(True)
        self.floating_nav_action.setChecked(False)
        self.floating_nav_action.blockSignals(old)
        dialog.hide();dialog.deleteLater()

    def toggle_fullscreen_view(self,enabled):
        if enabled:
            self._fullscreen_state=(self.saveState(),self.menuBar().isVisible(),self.statusBar().isVisible(),self.isMaximized())
            for panel in self._work_docks:panel.hide()
            for bar in self._workspace_bars:bar.hide()
            self.menuBar().hide();self.statusBar().hide()
            self.showFullScreen()
            self.exit_fullscreen_action.setEnabled(True)
            self.canvas.setFocus()
        elif self._fullscreen_state is not None:
            state,menu,status,maximized=self._fullscreen_state
            self._fullscreen_state=None
            self.exit_fullscreen_action.setEnabled(False)
            if maximized:self.showMaximized()
            else:self.showNormal()
            self.restoreState(state)
            self.menuBar().setVisible(menu);self.statusBar().setVisible(status)
            self.sync_right_toggle()

    def set_slim_toolbar(self,enabled):
        # Keep file opening and ROI actions visible; wheel/zoom/rotation remain in quick bar.
        for action in self._workspace_bars[0].actions():
            if action.text() in ("合成演示","放大","缩小","水平翻转","垂直翻转","方向复位"):
                action.setVisible(not enabled)

    def remember_layout_changed(self,enabled):
        self.settings.setValue("workspace/remember",enabled)
        if not enabled:
            self.settings.remove("workspace/state-v2")
            self.settings.remove("workspace/geometry-v2")
            self.settings.remove("workspace/left-visible")
            self.settings.remove("workspace/right-visible")

    def restore_workspace_preferences(self):
        if not self.remember_layout_action.isChecked():return
        geometry=self.settings.value("workspace/geometry-v2")
        state=self.settings.value("workspace/state-v2")
        if geometry is not None:self.restoreGeometry(geometry)
        if state is not None:self.restoreState(state)
        # Explicit visibility survives Qt dock-state restore differences across platforms.
        self._left_dock.setVisible(self.settings.value("workspace/left-visible",True,type=bool))
        if not self.settings.value("workspace/right-visible",True,type=bool):
            for dock in self._work_docks[1:]:dock.hide()
        self.slim_toolbar_action.setChecked(self.settings.value("workspace/slim",False,type=bool))
        self.sync_right_toggle()

    def save_workspace_preferences(self):
        if not self.remember_layout_action.isChecked():return
        self._saiviewer_timer.stop()
        self.saiviewer_auto_sync_tick()
        if self.fullscreen_action.isChecked():self.fullscreen_action.setChecked(False)
        state=self._compact_state if self._compact_state is not None else self.saveState()
        self.settings.setValue("workspace/state-v2",state)
        self.settings.setValue("workspace/geometry-v2",self.saveGeometry())
        if self._compact_state is not None:
            self.compact_action.setChecked(False)
        self.settings.setValue("workspace/left-visible",not self._left_dock.isHidden())
        self.settings.setValue("workspace/right-visible",any(not d.isHidden() for d in self._work_docks[1:]))
        self.settings.setValue("workspace/slim",self.slim_toolbar_action.isChecked())
        self.settings.sync()

    def set_compact_view(self,enabled):
        if enabled:
            if self._compact_state is None:self._compact_state=self.saveState()
            for panel in self._work_docks:panel.hide()
        elif self._compact_state is not None:
            state=self._compact_state;self._compact_state=None
            self.restoreState(state)

    def reset_workspace(self):
        self.fullscreen_action.setChecked(False)
        self.floating_nav_action.setChecked(False)
        self.slim_toolbar_action.setChecked(False)
        self.compact_action.setChecked(False)
        self._compact_state=None
        self.restoreState(self._normal_layout)
        self.file_toggle.setChecked(False)
        self.slide_filter.clear()
        self.initialize_rail_sizes()
        self.sync_right_toggle()

    def roi_move_preflight(self):
        if not self._roi_archive_valid:return False
        if self.active_path is None:return True
        # Check the existing archive before changing geometry.
        self.save_roi_annotations()
        return self._roi_archive_valid

    def sync_quick_mode(self,*args):
        mode=self.roi_panel.mode.currentData()
        if mode=="micrometres":mode="pixels"
        for key,action in self.quick_modes.items():
            action.setChecked(key==mode)

    def quick_roi_mode(self,mode):
        if self.compact_action.isChecked():self.compact_action.setChecked(False)
        self.roi_panel.mode.setCurrentIndex(self.roi_panel.mode.findData(mode))
        self.sync_quick_mode()
        if mode!="pan":
            self._roi_dock.show();self._roi_dock.raise_()
            self.roi_scroll.ensureWidgetVisible(self.roi_panel.mode)
        self.canvas.setFocus()

    def show_color_panel(self):
        if self.compact_action.isChecked():self.compact_action.setChecked(False)
        target=self._brightfield_dock if self.brightfield_panel.isEnabled() else self._fluorescence_dock
        target.show();target.raise_()

    def choose_measurement_mode(self,mode):
        self.roi_panel.mode.setCurrentIndex(self.roi_panel.mode.findData(mode))
        self.canvas.setFocus()
        self.statusBar().showMessage("点击两点完成直线；多边形逐点点击，右键或Enter结束；Esc取消未完成测量",8000)

    def toggle_measurements(self):
        self.canvas.measure_visible=not self.canvas.measure_visible
        self.canvas.update()

    def save_measurements(self):
        if self._restoring_rois or self.active_path is None or self.canvas.reader is None or not self.canvas.measure_valid:
            return
        try:
            from .roi_archive import source_signature
            sig=source_signature(self.active_path,self.canvas.reader)
            if sig!=self._measurement_source:raise ValueError("源文件发生变化，禁止覆盖测量档案")
            rows=measure.encode(self.canvas.measurements,self.canvas.reader.info)
            self.settings.setValue(measure.key(sig),json.dumps(rows,ensure_ascii=False,allow_nan=False))
            self.settings.sync()
            if self.settings.status()!=QSettings.Status.NoError:raise OSError("测量保存失败")
            if rows and self._roi_archive_valid:self.save_roi_annotations()
        except Exception as exc:
            self.canvas.measure_valid=False
            self.statusBar().showMessage("测量未保存："+str(exc),10000)

    def restore_measurements(self,path,reader):
        self._measurement_source=None
        self.canvas.measure_valid=True
        self.canvas.measurements=[]
        if path is None:return
        try:
            from .roi_archive import source_signature
            self._measurement_source=source_signature(path,reader)
            raw=self.settings.value(measure.key(self._measurement_source),"[]")
            self.canvas.measurements=measure.decode(json.loads(raw),reader.info)
        except Exception as exc:
            self.canvas.measure_valid=False
            self.statusBar().showMessage("测量档案读取失败，禁止覆盖："+str(exc),10000)

    def manage_measurements(self):
        c=self.canvas
        if c.reader is None:return
        dialog=QDialog(self);dialog.setWindowTitle("自由测量记录")
        layout=QVBoxLayout(dialog);items=QListWidget();layout.addWidget(items)
        def refresh():
            items.clear()
            for i,r in enumerate(c.measurements,1):
                items.addItem(f"M{i} · {r.group} · {r.label} · "+measure.summary(r,c.reader.info))
        def locate():
            i=items.currentRow()
            if 0<=i<len(c.measurements):
                pts=c.measurements[i].points
                c.center=QPointF(sum(x for x,y in pts)/len(pts),sum(y for x,y in pts)/len(pts));c.refresh()
        def edit():
            i=items.currentRow()
            if not c.measure_valid or not 0<=i<len(c.measurements):return
            r=c.measurements[i];d=QDialog(dialog);d.setWindowTitle("测量标注");form=QFormLayout(d)
            fields=[]
            for title,value,n in (("组别",r.group,80),("名称",r.label,120),("备注",r.note,500)):
                f=QLineEdit(value);f.setMaxLength(n);fields.append(f);form.addRow(title,f)
            b=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            b.accepted.connect(d.accept);b.rejected.connect(d.reject);form.addRow(b)
            if d.exec()==QDialog.DialogCode.Accepted:
                c.measurements[i]=replace(r,group=fields[0].text(),label=fields[1].text(),note=fields[2].text())
                c.measurements_changed.emit();c.update();refresh()
        def remove():
            i=items.currentRow()
            if c.measure_valid and 0<=i<len(c.measurements) and QMessageBox.question(dialog,"删除","删除所选测量记录？")==QMessageBox.StandardButton.Yes:
                c.measurements.pop(i);c.measurements_changed.emit();c.update();refresh()
        for title,fn in (("定位",locate),("编辑组别 / 备注",edit),("删除",remove),("关闭",dialog.accept)):
            b=QPushButton(title);b.clicked.connect(fn);layout.addWidget(b)
        items.itemActivated.connect(lambda item:locate())
        refresh();dialog.exec()

    def export_free_measurements(self):
        c=self.canvas
        if c.reader is None or not c.measurements:return
        path,_=QFileDialog.getSaveFileName(self,"导出自由测量","","CSV (*.csv)")
        if path:
            try:measure.write_csv(path,c.measurements,c.reader.info,self.source)
            except Exception as exc:QMessageBox.warning(self,"测量未导出",str(exc))

    def export_overview_figure(self):
        from .overview_export import export_overview
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid or not c.history_reviewed:
            QMessageBox.warning(self,"不能导出","请先打开切片并核对历史标注及归档。");return
        eligible=[r for r in c.rois if not r.legacy_source]
        if not eligible:return
        dialog=QDialog(self);dialog.setWindowTitle("全景及局部图 · image-layout")
        layout=QVBoxLayout(dialog)
        note=QLabel("手动选择1–8个ROI；全景以原始切片方向显示。保留当前显示参数，分别计算比例尺，输出不遮盖组织的独立比例尺底边。")
        note.setWordWrap(True);layout.addWidget(note)
        items=QListWidget();layout.addWidget(items)
        for r in eligible:
            item=QListWidgetItem(f"{r.group} · {r.label or r.uid[:8]} · {r.width}×{r.height} · 已导出{r.export_count}次")
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked);items.addItem(item)
        form=QFormLayout();layout.addLayout(form)
        size=QComboBox();size.addItems(["1200","2000","3200"]);size.setCurrentText("2000")
        form.addRow("全景最长边（px，上限）",size)
        scale=QCheckBox("添加物理比例尺（推荐）");scale.setChecked(True);form.addRow(scale)
        overview=QLineEdit();overview.setPlaceholderText("留空自动，例如1000表示1 mm")
        detail=QLineEdit();detail.setPlaceholderText("留空自动，例如50")
        form.addRow("全景标尺长度（μm）",overview);form.addRow("局部标尺长度（μm）",detail)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        selected=tuple(r for i,r in enumerate(eligible) if items.item(i).checkState()==Qt.CheckState.Checked)
        if not 1<=len(selected)<=8:
            QMessageBox.warning(self,"选择范围","请选择1–8个ROI");return
        if any(r.export_count for r in selected) and QMessageBox.question(self,"再次导出","包含已导出区域，确认用于组图的再次导出？")!=QMessageBox.StandardButton.Yes:return
        try:
            ob=float(overview.text()) if overview.text().strip() else None
            db=float(detail.text()) if detail.text().strip() else None
            if scale.isChecked() and (c.reader.info.pixel_size_x_um is None or c.reader.info.pixel_size_y_um is None):
                if ob is not None or db is not None:raise ValueError("没有可信校准，不能指定物理长度")
                if QMessageBox.question(self,"缺少物理校准","该切片无法生成可靠比例尺。是否继续导出无标尺图？")!=QMessageBox.StandardButton.Yes:return
        except ValueError as exc:QMessageBox.warning(self,"比例尺参数错误",str(exc));return
        parent=QFileDialog.getExistingDirectory(self,"选择全景组图保存目录")
        if not parent:return
        from uuid import uuid4
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        target=Path(parent)/("overview_"+uuid4().hex[:12])
        if not self.export_preflight():return
        reader=c.reader
        opts=dict(source=self.active_path,expected_source=self._measurement_source,channels=c.channels,
                  styles=c.fluorescence,brightfield=c.brightfield,max_side=int(size.currentText()),
                  overview_bar=ob,detail_bar=db,scale=scale.isChecked())
        import threading
        cancel=threading.Event()
        c.external_read=True;c.timer.stop()
        try:
            c.wait_for_read()
            run_modal_task(self,lambda:export_overview(reader,selected,target,cancel=cancel,**opts),"正在导出全景和局部展示图…",cancel=cancel)
            if not self.record_published_rois(selected,target):return
            if QMessageBox.question(self,"全景组图已保存","在image-layout打开assay-matrix.json。是否打开目录？")==QMessageBox.StandardButton.Yes:
                self.open_image_layout_workspace(target)
        except ExportCancelled:self.statusBar().showMessage("全景导出已取消；没有发布新图片",6000)
        except Exception as exc:QMessageBox.warning(self,"导出未完成",str(exc))
        finally:c.external_read=False;c.refresh();self.navigator.rebuild()

    def export_image_layout(self):
        from .image_layout_bridge import list_bundles,inspect_bundle,row_label,build_project
        folder=QFileDialog.getExistingDirectory(self,"选择已导出的ROI或批次目录")
        if not folder:return
        mode,ok=QInputDialog.getItem(self,"组图类型","选择展示图类型",["免疫荧光单通道 + Merge","明场 / IHC RGB"],0,False)
        if not ok:return
        mode="if" if mode.startswith("免疫") else "ihc"
        try:
            paths=list_bundles(folder)
            choices=[];issues=[]
            for p in paths:
                try:choices.append((p,inspect_bundle(p,mode)))
                except Exception as exc:issues.append(f"{p.parent.name}: {exc}")
            if not choices:raise ValueError("没有兼容PNG展示图。请先按对应模式导出。"+("\n"+issues[0] if issues else ""))
            dialog=QDialog(self);dialog.setWindowTitle("image-layout · 选择展示ROI");dialog.resize(760,560)
            layout=QVBoxLayout(dialog)
            note=QLabel(f"可用 {len(choices)} 个ROI；不兼容 {len(issues)} 个。每行一个手选视野（不是独立生物学重复）；每工程最多12行、96格。不同切片保留自己的显示参数，请核对同批一致性。")
            note.setWordWrap(True);layout.addWidget(note)
            items=QListWidget();layout.addWidget(items,1)
            for p,b in choices:
                item=QListWidgetItem(row_label(b)+" | "+Path(b["manifest"]["source"]).name)
                item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(Qt.CheckState.Unchecked);items.addItem(item)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted:return
            selected=[p for i,(p,b) in enumerate(choices) if items.item(i).checkState()==Qt.CheckState.Checked]
            if not 1<=len(selected)<=12:raise ValueError("请选择1–12个ROI")
            parent=QFileDialog.getExistingDirectory(self,"选择组图工程保存目录")
            if not parent:return
            from uuid import uuid4
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            target=Path(parent)/("image_layout_"+uuid4().hex[:12])
            result=self.ssi_task(lambda:build_project(selected,target,mode=mode),"正在生成原图字节及来源清单…")
            if QMessageBox.question(self,"组图工程已生成",f"{result['images']} 张展示图。请在 image-layout 实验矩阵中打开 assay-matrix.json；保留来源清单。是否打开目录？")==QMessageBox.StandardButton.Yes:
                self.open_image_layout_workspace(target)
        except Exception as exc:QMessageBox.warning(self,"组图工程未生成",str(exc))

    def export_multiple_slides(self):
        from .multi_slide_export import run_batch
        from .roi_archive import source_signature
        self.save_active_view()
        choices=[]
        for path in sorted(self.reviewed_export_paths):
            entry=self.project_snapshots.get(path)
            if entry is None or path in self.project_pending:continue
            arc=entry["archive"]
            if not Path(path).is_file():continue
            stat=Path(path).stat()
            if (stat.st_size,stat.st_mtime_ns)!=(arc["source"]["size"],arc["source"]["mtime_ns"]):continue
            for row in arc["rois"]:
                if not row["legacy_source"]:choices.append((entry,row))
        if not choices:
            QMessageBox.information(self,"无待导出区域","请先逐张打开切片、核对历史标注并手动选择ROI。只纳入本次会话已核对的切片。")
            return
        dialog=QDialog(self);dialog.setWindowTitle("跨切片导出 · 手动选区")
        dialog.resize(760,540)
        layout=QVBoxLayout(dialog)
        hint=QLabel("只提取各切片已经选好的ROI，沿用其独立调色方案。默认勾选未导出的区域；不自动选区、不统一坐标、不自动缩放。")
        hint.setWordWrap(True);layout.addWidget(hint)
        items=QListWidget();layout.addWidget(items,1)
        for entry,r in choices:
            label=f"{Path(entry['path']).name} | {r['group'] or '未分组'} | {r['label'] or r['uid'][:8]} | {r['width']}×{r['height']} | 已导出{r['export_count']}次"
            item=QListWidgetItem(label)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if r["export_count"] else Qt.CheckState.Checked);items.addItem(item)
        native=QCheckBox("同时导出原始位深TIFF（含旋转或解码RGB时整批拒绝）");layout.addWidget(native)
        scale=QCheckBox("添加比例尺（仅有物理校准）");scale.setChecked(True);layout.addWidget(scale)
        labels=QCheckBox("添加通道标注");labels.setChecked(True);layout.addWidget(labels)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        selected=[(e,r) for i,(e,r) in enumerate(choices) if items.item(i).checkState()==Qt.CheckState.Checked]
        if not selected:return
        if any(r["export_count"] for _,r in selected) and QMessageBox.question(self,"重复导出","包含已导出区域，确认再次导出？")!=QMessageBox.StandardButton.Yes:return
        jobs={}
        for entry,r in selected:
            path=entry["path"]
            sig=entry["archive"]["source"]
            key=result_registry.index_key(sig).replace("analysis_receipts/","roi_annotations/",1)
            job=jobs.setdefault(path,dict(entry=entry,uids=[],aliases=self.export_aliases.get(key)))
            job["uids"].append(r["uid"])
        # Compare JSON-normalized local archive before export; no stale snapshots.
        def canonical(obj):return json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False)
        def archive_setting(arc):
            return result_registry.index_key(arc["source"]).replace("analysis_receipts/","roi_annotations/",1)
        def assert_current(arc):
            self.settings.sync()
            raw=self.settings.value(archive_setting(arc))
            if raw is None or canonical(json.loads(raw))!=canonical(arc):raise ValueError("本机ROI记录已变化："+arc["source"]["path"])
        try:
            for job in jobs.values():assert_current(job["entry"]["archive"])
        except Exception as exc:QMessageBox.warning(self,"归档冲突",str(exc));return
        parent=QFileDialog.getExistingDirectory(self,"选择跨切片导出目录")
        if not parent:return
        from uuid import uuid4
        import threading
        target=Path(parent)/("BioSlide_multi_"+uuid4().hex[:12])
        cancel=threading.Event();done=[0,0]
        def report(n,total):done[:]=[n,total]
        c=self.canvas
        native_value,scale_value,labels_value=native.isChecked(),scale.isChecked(),labels.isChecked()
        jar=self.jar
        c.external_read=True;c.timer.stop()
        published=False
        try:
            c.wait_for_read()
            updates,summary=run_modal_task(self,lambda:run_batch(list(jobs.values()),target,
                jar=jar,native=native_value,scale=scale_value,labels=labels_value,cancel=cancel,progress=report),
                "准备跨切片导出…",cancel=cancel,progress=lambda:f"已处理 {done[0]}/{len(selected)} 个ROI")
            published=True
            # Recheck every archive before any counter updates.
            for row in updates:assert_current(row["before"])
            for row in updates:
                path=row["path"];after=row["after"]
                self.settings.setValue(archive_setting(after),canonical(after))
                self.project_snapshots[path]={**self.project_snapshots[path],"archive":after}
                if path==self.active_path:
                    self._roi_saved_raw=canonical(after)
                    c.rois=[ROI(**r) for r in after["rois"]]
            self.settings.sync()
            if self.settings.status()!=QSettings.Status.NoError:raise OSError("计数保存失败")
            c.rois_changed.emit();c.update()
            QMessageBox.information(self,"导出完成",f"{summary['slide_count']} 张切片，{summary['roi_count']} 个ROI。\n{target}")
        except ExportCancelled:
            self.statusBar().showMessage("批量导出已取消；没有发布新图片",6000)
        except Exception as exc:
            QMessageBox.warning(self,"输出已保存但计数需核对" if published else "批量导出未完成",str(exc)+(f"\n输出：{target}" if published else ""))
        finally:
            c.external_read=False;c.refresh();self.navigator.rebuild()

    def project_entries(self):
        self.save_active_view()
        # Include pending/missing sources even if not on the currently accessible list.
        records=[]
        for key in self.settings.allKeys():
            if key.startswith("roi_annotations/"):
                try:
                    records.append(json.loads(self.settings.value(key)))
                except (ValueError,TypeError):
                    # Unparseable archive cannot be safely assigned to any source.
                    raise ValueError("本机存在无法读取的ROI归档；请先备份并核对本机设置")
        entries=[]
        for path in sorted(self.file_paths|set(self.project_pending)):
            if path in self.project_pending:
                entries.append(self.project_pending[path])
                continue
            if path==self.active_path and not self._roi_archive_valid:
                raise ValueError("当前切片归档存在冲突，不能保存为已核对项目")
            if path in self.project_snapshots:
                entries.append(self.project_snapshots[path])
            elif Path(path).is_file():
                entries.append(project.local_entry(path,records))
            else:
                entries.append(project.placeholder(path))
        # Capture the latest local receipts for every archived source, including
        # unopened slides. Pending entries already carry their original references.
        for i,entry in enumerate(entries):
            arc=entry["archive"]
            if arc is None or any(entry is pending for pending in self.project_pending.values()):
                continue
            if entry["path"]==self.active_path and not self.canvas.measure_valid:
                raise ValueError("当前测量档案存在冲突")
            measured=json.loads(self.settings.value(measure.key(arc["source"]),"[]"))
            if measured:
                measure.decode(measured,project._info(arc["source"]))
                entries[i]={**entries[i],"measurements":measured}
            raw=self.settings.value(result_registry.index_key(arc["source"]),"[]")
            refs=result_registry.validate_receipts(json.loads(raw),arc["source"],allow_detached=True)
            if refs:
                entries[i]={**entries[i],"result_receipts":refs}
        return entries

    def toggle_recovery(self,enabled):
        self.recovery_enabled=bool(enabled)
        self.settings.setValue("project_recovery_enabled",self.recovery_enabled)
        self.settings.sync()

    def autosave_project(self,closing=False):
        if not self.recovery_enabled or not (self.file_paths or self.project_pending):
            return
        if self._restoring_rois or getattr(self.canvas,'external_read',False) or (not closing and QApplication.activeModalWidget() is not None):
            return
        try:
            entries=self.project_entries()
            if self.recovery.save(entries):
                self.statusBar().showMessage("本机恢复快照已保存（不覆盖手动项目）",3500)
        except Exception as exc:
            self.statusBar().showMessage("自动恢复快照未更新，保留上一有效版本："+str(exc),10000)

    def open_recovery(self):
        path,_=QFileDialog.getOpenFileName(self,"选择恢复快照",str(self.recovery.folder),"BioSlide 项目 (*.bioslide)")
        if not path:return
        try:
            entries=project.load_project(path)
            # Explicit restore, same conflict protections as an ordinary project.
            missing=self.import_project_entries(entries)
            self.statusBar().showMessage(f"恢复清单已载入；{missing} 张路径缺失。逐张打开核对。",10000)
        except Exception as exc:QMessageBox.warning(self,"恢复失败",str(exc))

    def save_project_file(self):
        try:
            entries=self.project_entries()
            if not entries:
                raise ValueError("请先添加切片")
            path,_=QFileDialog.getSaveFileName(self,"保存科研项目（不含原始图像）","","BioSlide 项目 (*.bioslide)")
            if not path:
                return
            if not path.lower().endswith(".bioslide"):
                path+=".bioslide"
            project.save_project(path,entries)
            unknown=sum(e["archive"] is None for e in entries)
            count=sum(len(e.get("result_receipts",[])) for e in entries)
            QMessageBox.information(self,"项目已保存",f"{len(entries)} 张切片记录；{unknown} 张未归档（历史未知）；{count} 个分析运行引用。原图及分析输出文件需另行保留。")
        except Exception as exc:
            QMessageBox.warning(self,"项目未保存",str(exc))

    def import_project_entries(self,entries):
        # Merge list only; apply records when a source reader is open and validated.
        incoming={e["path"]:e for e in entries}
        if set(incoming)&set(self.project_pending):
            raise ValueError("已有待恢复的同路径项目记录；请先核对或保存，不自动覆盖")
        if self.active_path in incoming:
            self.demo() # safely save/close active real reader before pending restoration
        self.project_pending.update(incoming)
        self.add_paths([p for p in incoming if Path(p).is_file()])
        missing=sum(not Path(p).is_file() for p in incoming)
        return missing

    def open_project_file(self):
        path,_=QFileDialog.getOpenFileName(self,"打开科研项目","","BioSlide 项目 (*.bioslide)")
        if not path:
            return
        try:
            entries=project.load_project(path)
            if QMessageBox.question(self,"合并项目清单",
                f"载入 {len(entries)} 张切片记录。不会覆盖已有ROI；逐张打开时恢复并核对历史。缺失文件需重新关联。是否继续？")!=QMessageBox.StandardButton.Yes:
                return
            missing=self.import_project_entries(entries)
            self.statusBar().showMessage(f"项目清单已载入；{missing} 张路径缺失。双击切片逐一恢复。",10000)
        except Exception as exc:
            QMessageBox.warning(self,"项目打开失败",str(exc))

    def relink_project_entry(self,old,new):
        if old not in self.project_pending:
            raise ValueError("没有待恢复项目记录")
        if old==self.active_path:
            self.demo()
        new=str(Path(new).resolve())
        entry=self.project_pending[old]
        if not Path(new).is_file() or select_backend(new)!=select_backend(entry["path"]):
            raise ValueError("目标文件不存在或格式不一致")
        if new!=old and (new in self.project_pending or new in self.file_paths):
            raise ValueError("目标已在切片列表中；不自动合并不同记录")
        if entry["archive"] is not None and Path(new).stat().st_size!=entry["archive"]["source"]["size"]:
            raise ValueError("目标文件大小与项目记录不一致")
        self.project_pending.pop(old)
        if new!=old:
            self.file_paths.discard(old)
            for i in range(self.files.count()-1,-1,-1):
                if self.files.item(i).data(Qt.ItemDataRole.UserRole)==old:
                    self.files.takeItem(i)
        self.project_pending[new]=entry
        self.project_relinked.discard(old)
        self.project_relinked.add(new)
        self.add_paths([new])

    def relink_project_file(self):
        paths=sorted(self.project_pending)
        if not paths:
            self.statusBar().showMessage("没有待恢复项目记录",4000)
            return
        old,ok=QInputDialog.getItem(self,"重新关联","选择待恢复记录",paths,0,False)
        if not ok:
            return
        new,_=QFileDialog.getOpenFileName(self,"选择同一张原始切片",str(Path(old).parent))
        if not new:
            return
        if QMessageBox.question(self,"确认原始切片身份",
             "请确认目标是同一张扫描片（包括配套文件）。尺寸等元数据不证明图像内容相同；恢复后必须核对历史位置。")!=QMessageBox.StandardButton.Yes:
            return
        try:
            self.relink_project_entry(old,new)
            self.statusBar().showMessage("关联已建立；请双击目标切片恢复并核对",6000)
        except Exception as exc:
            QMessageBox.warning(self,"关联失败",str(exc))

    def restore_project_entry(self,path,reader):
        entry=self.project_pending.get(path)
        if entry is None or not self._roi_archive_valid:
            return
        try:
            rows,view,recipe=project.restore_entry(entry,path,reader,self.canvas.rois,relinked=path in self.project_relinked)
            if not self.canvas.measure_valid:raise ValueError("测量档案存在冲突")
            measured=measure.merge(self.canvas.measurements,measure.decode(entry.get("measurements",[]),reader.info),reader.info)
            # Preflight result-reference merge before changing live ROI state.
            refs=result_registry.merge_receipts(self.result_receipts(),entry.get("result_receipts",[]))
            from .roi_archive import source_signature
            result_registry.validate_receipts(refs,source_signature(path,reader),allow_detached=True)
            if refs:
                self.save_result_receipts(refs)
            self.canvas.rois=rows
            self.canvas.measurements=measured
            self.states.pop(path,None)
            if view is not None:
                x,y,zoom,angle,channels,fx,fy=decode_view(path,reader,view,self.canvas.devicePixelRatioF())
                self.states[path]=(QPointF(x,y),zoom,angle,channels,fx,fy)
            self.display_states[path]=recipe
            self.batch_pending.pop(path,None)
            self.project_pending.pop(path)
            self.project_relinked.discard(path)
            self.roi_panel.archive_note.setText(f"项目恢复 {len(rows)} 个ROI，{len(refs)} 个定量结果引用；仍需核对历史状态")
        except Exception as exc:
            self._roi_archive_valid=False
            self.roi_panel.archive_note.setText("项目恢复冲突；原记录保留，禁止覆盖："+str(exc))

    def ssi_client(self,*,auto_start=False):
        from .ssi import SSIClient,DEFAULT_URL,connect_or_start
        if auto_start:
            url=str(self.settings.value("ssi_url",DEFAULT_URL)).strip() or DEFAULT_URL
            try:
                client=self.ssi_task(lambda:connect_or_start(url),"正在检查本机 SSI；若未运行，将启动已安装的 SSI.exe…")
                self.settings.setValue("ssi_url",url)
                return client
            except Exception as exc:
                QMessageBox.warning(self,"SSI未就绪",str(exc)+"\n未开始写入；原始切片保持不变。")
                return None
        url,ok=QInputDialog.getText(self,"本机SSI服务","请输入已启动SSI的本机HTTP地址及实际端口：",
                    text=str(self.settings.value("ssi_url","")))
        if not ok:
            return None
        try:
            client=SSIClient(url.strip())
            self.settings.setValue("ssi_url",url.strip())
            return client
        except ValueError as exc:
            QMessageBox.warning(self,"无效连接",str(exc))
            return None

    def ssi_task(self,fn,message="正在执行本机SSI操作；请勿同时编辑原切片。"):
        return run_modal_task(self,fn,message)

    def relocate_crop(self):
        from .relocate import load_query,find_candidates
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            return
        path,_=QFileDialog.getOpenFileName(self,"选择旧裁剪图（无拼图、比例尺或标注优先）",
            str(Path(self.source).parent),"图像 (*.png *.jpg *.jpeg *.tif *.tiff *.bmp)")
        if not path:
            return
        try:
            from PIL import Image
            with Image.open(path) as im:
                qw,qh=im.size
        except Exception as exc:
            QMessageBox.warning(self,"无法读取裁剪图",str(exc))
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("历史裁剪图片反向定位")
        form=QFormLayout(dialog)
        hint=QLabel("请指定旧图实际对应的原图像素宽高（不是缩放后文件尺寸），并选择对应荧光通道。只搜索当前场景。结果是候选，不能证明是同一区域。")
        hint.setWordWrap(True)
        form.addRow(hint)
        width,height=QLineEdit(str(qw)),QLineEdit(str(qh))
        form.addRow("原图宽度 px",width)
        form.addRow("原图高度 px",height)
        channel=QComboBox()
        channel.addItems(list(c.reader.info.channels))
        channel.setCurrentIndex(c.channels[0])
        form.addRow("扫描片通道",channel)
        plane=QComboBox()
        for label,value in (("灰度/亮度","luma"),("红","red"),("绿","green"),("蓝","blue")):
            plane.addItem(label,value)
        form.addRow("旧图通道",plane)
        rotate=QComboBox()
        rotate.addItems(["0","90","180","270"])
        form.addRow("旧图逆时针旋转 °",rotate)
        viewport=QCheckBox("仅在当前视野外接范围内搜索（大图建议）")
        form.addRow(viewport)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        try:
            w,h=float(width.text()),float(height.text())
            idx,component,angle=channel.currentIndex(),plane.currentData(),int(rotate.currentText())
            bounds=c.bounds() if viewport.isChecked() else None
            self.cancel_history_preview()
            c.history_reviewed=False
            # Suspend GUI decoding throughout matching; never concurrently access reader.
            c.external_read=True
            c.timer.stop()
            c.wait_for_read()
            reader=c.reader
            try:
                matches=self.ssi_task(lambda:find_candidates(reader,load_query(path,component,angle),
                    idx,w,h,bounds=bounds,source=Path(path).name),
                    "正在搜索历史裁剪位置；此操作不修改原始切片。")
            finally:
                c.external_read=False
                c.refresh()
                self.navigator.rebuild()
            self.relocation_pending=True
            self.roi_panel.show_preview([m.roi for m in matches])
            self.roi_panel.history_note.setText(
                f"找到 {len(matches)} 个候选（不是匹配概率）。请选择一个候选逐项对照原图；确认仅归档当前选择。"+
                (" 低相似度或近似并列候选需特别谨慎。" if matches and (matches[0].score<.65 or len(matches)>1 and matches[0].score-matches[1].score<.03) else ""))
        except Exception as exc:
            self.roi_panel.history_note.setText("反向定位未完成："+str(exc))
            QMessageBox.warning(self,"反向定位未完成",str(exc))

    def ssi_probe(self):
        client=self.ssi_client()
        if client is None:
            return
        try:
            version=self.ssi_task(client.version)
            QMessageBox.information(self,"SSI连接响应",str(version))
        except Exception as exc:
            QMessageBox.warning(self,"SSI连接失败",str(exc))

    def ssi_import(self):
        from .ssi import fetch_history
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            return
        if Path(self.active_path).suffix.lower()!=".mrxs":
            QMessageBox.warning(self,"不支持","此实验性SSI入口仅针对MRXS")
            return
        client=self.ssi_client()
        if client is None:
            return
        c.history_reviewed=False
        self.cancel_history_preview()
        source=self.active_path
        try:
            obj=self.ssi_task(lambda:fetch_history(client,source))
            meta=obj["bioslide_ssi_image"]
            lv=c.reader.info.levels[0]
            if (meta["width"],meta["height"])!=(lv.width,lv.height):
                raise ValueError("SSI尺寸与当前读取器不一致；请导出GeoJSON并手动校准")
            rows,issues=decode_geojson(obj,c.reader.info,source="SSI:"+Path(source).name)
            self.history_issues=issues
            self.roi_panel.show_preview(rows)
            self.roi_panel.history_note.setText(f"SSI只读结果：待核对 {len(rows)} 项；未恢复 {len(issues)} 项。尺寸一致不代表坐标一致。\n"+"\n".join(issues[:8]))
        except Exception as exc:
            self.roi_panel.history_note.setText("SSI导入失败："+str(exc))
            QMessageBox.warning(self,"SSI导入失败",str(exc))

    def ssi_export_copy(self):
        from .ssi import write_copy
        import tempfile
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            return
        if Path(self.active_path).suffix.lower()!=".mrxs" or not any(not r.legacy_source for r in c.rois):
            QMessageBox.warning(self,"不支持","需要打开MRXS并至少有一个BioSlide新增ROI")
            return
        if not c.history_reviewed:
            QMessageBox.warning(self,"尚未核对","先核对历史标注状态及坐标")
            return
        parent=QFileDialog.getExistingDirectory(self,"选择新副本的上级目录")
        if not parent:
            return
        source=Path(self.active_path)
        target=Path(parent)/(source.stem+"_BioSlide_copy")
        if target.exists():
            QMessageBox.warning(self,"目录已存在","不覆盖已有副本，请选择其他上级目录")
            return
        if QMessageBox.question(self,"确认实验性迁移",
            "仅写入新MRXS副本，可能占用数GB磁盘。确认已关闭其他写入此切片的程序、在原查看器核对坐标，并允许创建副本？真实厂商兼容尚未验证。")!=QMessageBox.StandardButton.Yes:
            return
        client=self.ssi_client(auto_start=True)
        if client is None:
            return
        try:
            with tempfile.TemporaryDirectory(prefix="bioslide-ssi-") as temp:
                backup=Path(temp)/"roi.json"
                export_portable(backup,source,c.reader,tuple(c.rois))
                result=self.ssi_task(lambda:write_copy(client,source,backup,target,confirmed=True))
            QMessageBox.information(self,"SSI回读通过（仍需人工核对）",
                f"新增 {len(result['inserted'])} 项；请使用CaseViewer打开新副本核对。报告：{target/'ssi_verification.json'}")
        except Exception as exc:
            QMessageBox.warning(self,"SSI迁移未完成",str(exc)+"\n若副本已创建，请检查该目录；不要盲目重试。")

    def save_geojson(self):
        c=self.canvas
        if c.reader is None or not c.rois or not self._roi_archive_valid:
            return
        path,_=QFileDialog.getSaveFileName(self,"导出原图像素坐标GeoJSON",
            str(Path(self.source).stem)+".geojson","GeoJSON (*.geojson)")
        if path:
            try:
                export_geojson(path,c.reader,c.rois)
                QMessageBox.information(self,"交换文件已保存",
                    "GeoJSON已导出。可供支持此格式的第三方工具使用。CaseViewer / SaiViewer尚未验证直接导入；未修改原始切片。")
            except (OSError,ValueError,TypeError) as exc:
                QMessageBox.warning(self,"导出失败",str(exc))

    def save_olyvia_current(self):
        c=self.canvas
        if c.reader is None or c.external_read or not self.active_path or Path(self.active_path).suffix.lower()!='.vsi':return
        if not self._roi_archive_valid or not c.history_reviewed or c.history_preview:
            QMessageBox.information(self,'先核对历史','请先确认历史标注及历史状态，再直接保存当前 VSI。');return
        selected=tuple(r for r in c.rois if not r.legacy_source)
        if not selected:
            self.statusBar().showMessage('当前没有新增的 BioSlide ROI；原有 OlyVIA 标记已保留。',6000);return
        reader,path=c.reader,self.active_path
        options=dict(jar=getattr(reader,'jar',self.jar),series=reader.series,z=reader.z,t=reader.t)
        reviewed=c.history_reviewed
        report=None;error=None;expected=None
        c.external_read=True;c.timer.stop()
        try:
            c.wait_for_read()
            self.save_active_view()
            if not self._roi_archive_valid:raise ValueError('源项目已变化，或本地 ROI 归档无法保存，请先刷新并核对')
            from .roi_archive import source_signature
            if source_signature(path,reader)!=self._measurement_source:
                raise ValueError('源项目在打开后变化，请先刷新并核对')
            meta=self._olyvia_meta or olyvia.load(path,reader)
            import hashlib
            expected=hashlib.sha256(meta['raw']).hexdigest()
            report=run_modal_task(self,lambda:olyvia_write.save_current(path,reader,selected,
                expected_sha256=expected,release_reader=reader.close),
                '正在直接保存当前 VSI 的 ROI，自动备份并校验标注…')
        except Exception as exc:error=str(exc)
        finally:
            c.external_read=False
            if getattr(reader,'_closed',False):
                try:
                    # The previous archive was saved before releasing the decoder.
                    # Rebind it only through the existing calibrated recovery checks.
                    self.attach(open_slide(path,**options),path,path_key=path)
                    if self._roi_archive_valid and not self.history_issues:
                        import hashlib
                        expected_current=report['output_sha256'] if report is not None else expected
                        if expected_current and hashlib.sha256(Path(path).read_bytes()).hexdigest()==expected_current:
                            self.cancel_history_preview()
                            c.history_reviewed=reviewed
                            self.save_roi_annotations()
                except Exception as exc:
                    self._roi_archive_valid=False;c.history_reviewed=False
                    c.timer.stop()
                    error=(error+'\n' if error else '')+'重新打开切片失败：'+str(exc)
            else:c.refresh()
        if error:
            QMessageBox.warning(self,'直接保存未完成',error)
            return
        if report is not None:
            if report.get('unchanged'):
                message='ROI 已保存；本次没有更改，无需重复备份。'
            else:
                message=f"已直接保存 {len(selected)} 个 ROI 到当前 VSI；自动备份：{report['backup']}。请在 OlyVIA 重新打开此切片。"
            self.roi_panel.history_note.setText(message)
            self.statusBar().showMessage(message,12000)

    def save_olyvia_copy(self):
        c=self.canvas
        if c.reader is None or c.external_read or not self.active_path or Path(self.active_path).suffix.lower()!='.vsi':
            QMessageBox.information(self,'选择 VSI','请打开原始 VSI 的正确组织层。');return
        if not self._roi_archive_valid or not c.history_reviewed or c.history_preview:
            QMessageBox.information(self,'先核对历史','请先确认历史标注及历史状态，再导出回写副本。');return
        eligible=[r for r in c.rois if not r.legacy_source]
        if not eligible:
            QMessageBox.information(self,'没有新 ROI','请先在 BioSlide 新建需要传给 OlyVIA 的 ROI；历史保护区会保留在副本中。');return
        dialog=QDialog(self);dialog.setWindowTitle('传给 OlyVIA · 选择 ROI')
        layout=QVBoxLayout(dialog)
        hint=QLabel('生成含完整配套像素文件的新 VSI 项目，保留已有标记。选择的 ROI 使用固定身份更新，不重复添加。删除不会自动传播。当前支持已验证的多边形测量结构；存储空间不足时停止导出。')
        hint.setWordWrap(True);layout.addWidget(hint)
        items=QListWidget();layout.addWidget(items)
        for roi in eligible:
            item=QListWidgetItem(f"{roi.group or '未分组'} · {roi.label or roi.uid[:8]} · {roi.width}×{roi.height}")
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if not c.selected_uids or roi.uid in c.selected_uids else Qt.CheckState.Unchecked)
            items.addItem(item)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        selected=tuple(r for i,r in enumerate(eligible) if items.item(i).checkState()==Qt.CheckState.Checked)
        if not selected:return
        folder=QFileDialog.getExistingDirectory(self,'选择 OlyVIA 副本输出目录')
        if not folder:return
        from datetime import datetime
        from threading import Event
        destination=Path(folder)/(Path(self.active_path).stem+'-OlyVIA-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
        cancel=Event()
        c.external_read=True;c.timer.stop()
        try:
            c.wait_for_read()
            from .roi_archive import source_signature
            if source_signature(self.active_path,c.reader)!=self._measurement_source:
                raise ValueError('源项目在打开后变化，请先刷新并核对')
            output,report=run_modal_task(self,lambda:olyvia_write.export_copy(self.active_path,c.reader,selected,destination,cancel=cancel),
                '正在生成 OlyVIA 副本并校验标记；大型切片需要复制配套图像文件…',cancel=cancel)
            box=QMessageBox(self)
            box.setWindowTitle('OlyVIA 副本已生成')
            box.setText(f"新增 {len(report['inserted'])} 项，更新 {len(report['updated'])} 项；副本共 {report['output_count']} 个标记。\n按 OlyVIA 像素中心对齐，最大取整 {report['max_rounding_pixels']:.3g} 原图像素。\n请在 OlyVIA 核对本次输出的组织层和边界。返回 BioSlide 时打开同一副本，并刷新历史标注。\n{output}")
            open_button=box.addButton('用 OlyVIA 打开副本',QMessageBox.ButtonRole.ActionRole)
            box.addButton('完成',QMessageBox.ButtonRole.AcceptRole)
            box.exec()
            if box.clickedButton()==open_button:
                executable=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'OlyVIA'/'xvViewer.exe'
                if executable.is_file():
                    import subprocess
                    subprocess.Popen([str(executable),str(output)])
                else:os.startfile(str(output))
        except Exception as exc:
            QMessageBox.warning(self,'副本导出未完成',str(exc))
        finally:
            c.external_read=False;c.refresh();self.navigator.rebuild()

    def save_portable(self):
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            return
        path,_=QFileDialog.getSaveFileName(self,"完整标注备份",
            str(Path(self.source).stem)+".bioslide-rois.json","BioSlide ROI (*.bioslide-rois.json)")
        if path:
            try:
                export_portable(path,self.active_path,c.reader,c.rois)
                self.statusBar().showMessage("完整标注备份已保存",5000)
            except (OSError,ValueError,TypeError) as exc:
                QMessageBox.warning(self,"导出失败",str(exc))

    def load_portable(self):
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            return
        path,_=QFileDialog.getOpenFileName(self,"恢复完整标注备份",
            str(Path(self.source).parent),"BioSlide ROI (*.bioslide-rois.json)")
        if not path:
            return
        try:
            rois,source_name=read_portable(path,self.active_path,c.reader)
            merged=merge_portable(c.rois,rois,c.reader.info)
            if QMessageBox.question(self,"确认同一原始切片",
                f"备份来源：{source_name}；{len(rois)}个标注。尺寸、位深、场景等元数据匹配，但不证明图像内容相同。请确认是同一张扫描片，并核对位置。合并不覆盖现有编辑。")==QMessageBox.StandardButton.Yes:
                c.rois=merged
                c.history_reviewed=False
                c.rois_changed.emit()
                self.roi_panel.history_note.setText("备份已恢复；请逐项检查坐标并确认历史状态。")
        except (OSError,ValueError,TypeError,KeyError) as exc:
            QMessageBox.warning(self,"恢复失败",str(exc))

    def scan_history(self,path):
        c=self.canvas
        self.history_issues=[]
        self._history_candidates=()
        self.roi_panel.show_preview([])
        c.history_reviewed=path is None
        self.roi_panel.olyvia_button.setEnabled(bool(path and Path(path).suffix.lower()=='.vsi'))
        if path is None:
            self.roi_panel.history_note.setText("演示数据")
            return
        try:
            found=candidates(path)
            self._history_candidates=found
            if Path(path).suffix.lower()=='.mrxs' and c.reader is not None:
                rows,issues=read_mrxs_caseviewer(path,c.reader.info)
                self.history_issues=list(issues)
                self.roi_panel.show_preview(rows)
                note=(f'CaseViewer MRXS 内嵌标注：发现 {len(rows)} 个多边形。请核对蓝色保护框与原软件位置后确认导入。'
                      if rows else '未读取到受支持的 MRXS 内嵌多边形；这不代表该切片没有其他类型或服务端标注。')
                if issues:note+=f' 未恢复 {len(issues)} 项。'
                self.roi_panel.history_note.setText(note+'\n'+'\n'.join(issues[:8]))
                return
            message=("发现可能的配套标注："+", ".join(p.name for p in found[:8]) if found else
                     "未发现已知命名的配套文件，不代表从未标注。")
            self.roi_panel.history_note.setText(message+"\n请导入历史标注或明确确认历史状态后再新增ROI。")
            if Path(path).suffix.lower()=='.vsi':
                self.refresh_olyvia_history()
        except (OSError,ValueError) as exc:
            self.roi_panel.history_note.setText("配套文件搜索失败："+str(exc))

    def refresh_olyvia_history(self):
        c=self.canvas
        if c.reader is None or c.external_read or not self.active_path or Path(self.active_path).suffix.lower()!='.vsi':
            return
        c.history_reviewed=False
        try:
            path=self.active_path
            stat=Path(path).stat()
            source=self._measurement_source or {}
            if (stat.st_size,stat.st_mtime_ns)!=(source.get('size'),source.get('mtime_ns')):
                # Reload metadata after the other viewer saves. A separate pixel/geometry
                # identity permits recovery; the original source-bound archive stays intact.
                reader=c.reader
                c.timer.stop()
                c.wait_for_read()
                options=dict(jar=getattr(reader,'jar',self.jar),series=reader.series,z=reader.z,t=reader.t)
                new_reader=open_slide(path,**options)
                self.file_options[path]=options
                self.attach(new_reader,path,path_key=path)
                return
            if not self._roi_archive_valid:
                raise ValueError('旧归档或像素身份无法核验，暂不能刷新；原保护区归档已保留')
            from .roi_archive import source_signature
            if source_signature(path,c.reader)!=self._measurement_source:
                raise ValueError('切片像素或配套文件已变化，请关闭后重新打开并核对')
            rows,issues=olyvia.history(path,c.reader,getattr(self,'_olyvia_meta',None))
            old=[r for r in c.rois if r.legacy_kind=='OlyVIA polygon']
            current={r.uid for r in rows}
            retained=sum(r.uid not in current for r in old)
            baselines=olyvia.sync_rows(path,getattr(self,'_olyvia_meta',None) or olyvia.load(path,c.reader),c.reader)
            _,conflicts=olyvia_write.merge_import(c.rois,rows,c.reader.info,baselines)
            self.cancel_history_preview()
            self.history_issues=list(issues)
            self.roi_panel.show_preview(rows)
            note=f'OlyVIA：当前组织层发现 {len(rows)} 个多边形，未恢复 {len(issues)} 项。'
            if rows:note+=' 请核对蓝色原顶点与原软件一致，再确认导入。'
            else:note+=' 未读出区域不代表从未标注；请核对原软件。'
            if retained:note+=f' {retained} 个旧保护区在新标记中已移动、修改或缺失，仍保留防重复，不自动删除。'
            if conflicts:note+=f' 有 {conflicts} 个返回 ROI 与本地位置或文字冲突；确认导入时同时保留原记录和返回位置的保护区。'
            if getattr(self,'_olyvia_recovered',False):note+=' 已按未变的配套文件及坐标校准恢复旧 ROI；需重新核对历史状态。'
            self.roi_panel.history_note.setText(note+'\n'+'\n'.join(issues[:8]))
        except Exception as exc:
            self.cancel_history_preview()
            self.history_issues=[str(exc)]
            self.roi_panel.history_note.setText('OlyVIA 标注未恢复，禁止将其视为无标注：'+str(exc))
            c.refresh()

    def refresh_saiviewer_history(self):
        c=self.canvas
        if c.reader is None or not self.active_path or not self._roi_archive_valid:
            return
        c.history_reviewed=False
        try:
            rows,issues,sidecar,_=saiviewer.read_tracepoints(self.active_path,c.reader.info)
            self.cancel_history_preview()
            self.history_issues=list(issues)
            if rows:
                self.roi_panel.show_preview(rows)
            self.roi_panel.history_note.setText(
                f"SaiViewer 当前侧车标注：{len(rows)} 个多边形，{len(issues)} 个项目未导入。请核对预览后确认导入。\n"
                f"文件：{sidecar['tracepoints']}\n"+"\n".join(issues[:8]))
        except Exception as exc:
            self.cancel_history_preview()
            self.history_issues=[str(exc)]
            self.roi_panel.history_note.setText("SaiViewer 标注未读取；没有改动本地 ROI："+str(exc))

    def write_saiviewer_rois(self):
        c=self.canvas
        if c.reader is None or not self.active_path or not self._roi_archive_valid:
            return
        if not c.history_reviewed:
            QMessageBox.warning(self,"尚未核对 SaiViewer 标注","先导入并核对 SaiViewer 当前标注；确认无遗漏后，点击‘确认历史状态’再写入。")
            return
        pending=[r for r in c.rois if not r.legacy_source and not r.export_count]
        if not pending:
            QMessageBox.information(self,"没有待同步 ROI","当前没有新的 BioSlide ROI 需要追加。")
            return
        if QMessageBox.question(self,"追加 BioSlide ROI 到 SaiViewer",
            f"将 {len(pending)} 个新 ROI 追加到 SaiViewer tracePoints.json。BioSlide 会先备份标注文件；必须关闭 SaiViewer 后继续。原始切片文件不会改写。确认继续？")!=QMessageBox.StandardButton.Yes:
            return
        try:
            result=run_modal_task(self,lambda:saiviewer.write_new_rois(
                self.active_path,c.reader.info,tuple(c.rois),confirmed=True),
                "正在安全追加 SaiViewer ROI，并创建原标注备份…")
            for uid in result["bioslide_uids"]:
                c.mark_exported(uid)
            QMessageBox.information(self,"SaiViewer 同步完成",
                f"新增 {len(result['added_ids'])} 个 ROI；识别并关联 {len(result['adopted_ids'])} 个已有 ROI。\n"
                f"标注文件：{result['tracepoints']}\n同步记录：{result['mapping']}\n"
                f"备份：{'; '.join(result['backup_paths']) if result['backup_paths'] else '原标注文件不存在，无需备份'}\n"
                "请重新打开或刷新该切片，在 SaiViewer 中核对位置和名称。")
        except Exception as exc:
            QMessageBox.warning(self,"SaiViewer 同步未完成",str(exc)+"\n原切片未写入；如已生成标注备份，请先核对备份和当前侧车内容。")

    def import_history(self):
        if self.canvas.reader is None or not self._roi_archive_valid:
            return
        path,_=QFileDialog.getOpenFileName(self,"选择历史标注文件",
                  str(Path(self.source).parent),"标注文件 (*.xml *.geojson *.json)")
        if not path:
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("历史标注坐标预览")
        form=QFormLayout(dialog)
        hint=QLabel("默认按原图Level 0像素坐标。仅在已知转换关系时修改比例和偏移；可使用负比例表示轴翻转。")
        hint.setWordWrap(True)
        form.addRow(hint)
        fields=[]
        for title,value in (("X比例","1"),("Y比例","1"),("X偏移（px）","0"),("Y偏移（px）","0")):
            box=QLineEdit(value)
            form.addRow(title,box)
            fields.append(box)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        self.cancel_history_preview()
        self.canvas.history_reviewed=False
        try:
            sx,sy,dx,dy=map(lambda b:float(b.text()),fields)
            reader_fn=read_caseviewer if Path(path).suffix.lower()=='.xml' else read_geojson
            rois,issues=reader_fn(path,self.canvas.reader.info,sx=sx,sy=sy,dx=dx,dy=dy)
            self.history_issues=issues
            self.roi_panel.show_preview(rois)
            self.roi_panel.history_note.setText(f"待核对 {len(rois)} 项；未恢复 {len(issues)} 项。黄色虚线是保护外接框，蓝线为导入顶点。\n"+"\n".join(issues[:8]))
        except Exception as exc:
            self.roi_panel.history_note.setText("导入失败，未改变原标注："+str(exc))

    def cancel_history_preview(self):
        self.roi_panel.show_preview([])
        self.history_issues=[]
        self.relocation_pending=False

    def confirm_history_import(self):
        c=self.canvas
        if c.reader is None or not c.history_preview or not self._roi_archive_valid:
            return
        incoming=c.history_preview
        if self.relocation_pending:
            index=self.roi_panel.history_pick.currentIndex()
            if not 0<=index<len(incoming):
                return
            incoming=[incoming[index]]
            message="请确认当前选择的候选与旧裁剪图实际组织结构一致。仅保存此候选保护区；不能证明图像身份。"
        else:
            message="请确认已将预览位置与原软件逐一核对（包括场景、比例、偏移和边界）。历史保护区不是可直接导出的原始ROI。"
            if all(r.legacy_kind=='OlyVIA polygon' for r in incoming):
                message+=' 返回 ROI 若与本地记录冲突，将同时保留修改前后的区域保护，不覆盖本地记录。'
        if self.history_issues:
            message+=f" 尚有 {len(self.history_issues)} 项未恢复，导入后仍需单独确认历史状态。"
        if QMessageBox.question(self,"确认历史坐标",message)!=QMessageBox.StandardButton.Yes:
            return
        try:
            if all(r.legacy_kind=='OlyVIA polygon' for r in incoming):
                baselines=olyvia.sync_rows(self.active_path,self._olyvia_meta or olyvia.load(self.active_path,c.reader),c.reader)
                c.rois,conflicts=olyvia_write.merge_import(c.rois,incoming,c.reader.info,baselines)
            elif all(r.legacy_kind=='SaiViewer polygon' for r in incoming):
                c.rois=saiviewer.merge_reviewed(c.rois,incoming,c.reader.info)
            else:c.rois=merge_reviewed(c.rois,incoming,c.reader.info)
        except ValueError as exc:
            QMessageBox.warning(self,"未导入",str(exc))
            return
        partial=bool(self.history_issues)
        self.cancel_history_preview()
        # Other annotation sources may still exist, even after a valid import.
        c.history_reviewed=False
        c.rois_changed.emit()
        self.roi_panel.history_note.setText("历史保护区已归档。"+("仍有未恢复项。" if partial else "")+" 请确认历史状态后继续裁剪。")

    def ack_history(self):
        c=self.canvas
        if c.reader is None or not self._roi_archive_valid or c.history_preview:
            return
        if QMessageBox.question(self,"确认历史状态",
            "是否已核对所有旧标注，或确认此切片没有需要保护的历史区域？未导入的标注无法参与防重复。确认后仅本次打开允许新增ROI。") == QMessageBox.StandardButton.Yes:
            c.history_reviewed=True
            if self._saiviewer_timer.isActive():QTimer.singleShot(0,self.saiviewer_auto_sync_tick)
            self.roi_panel.history_note.setText("历史状态已由用户确认（本次打开有效）")

    def open_image_layout_workspace(self,target):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        page=Path(str(self.settings.value("analysis/image-layout/matrix","")))
        if page.is_file() and page.name.casefold()=="matrix.html":
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(page)))
            self.statusBar().showMessage(f"image-layout 已打开；请在工作台载入 {Path(target)/'assay-matrix.json'}",10000)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def configure_analysis_engines(self):
        dialog=QDialog(self)
        dialog.setWindowTitle("独立定量工作站 · 本机环境")
        form=QFormLayout(dialog)
        note=QLabel("仅配置可信本机Python解释器和Adaptive Lab源码入口。Quant Pro须在对应环境安装最新版；不自动安装或下载。")
        note.setWordWrap(True);form.addRow(note)
        fields={}
        for key,title in (("quant-pro/python","Quant Pro Python"),("adaptive-lab/python","Adaptive Lab Python"),("adaptive-lab/app","Adaptive Lab app.py"),("image-layout/matrix","image-layout matrix.html")):
            row=QHBoxLayout()
            field=QLineEdit(str(self.settings.value("analysis/"+key,"")))
            field.setReadOnly(True);fields[key]=field
            button=QPushButton("选择…")
            def choose(checked=False,k=key,w=field):
                p,_=QFileDialog.getOpenFileName(dialog,"选择可信本机文件",w.text(),"Python源码 (app.py)" if k.endswith("/app") else "所有文件 (*)")
                if p:w.setText(p)
            button.clicked.connect(choose);row.addWidget(field);row.addWidget(button);form.addRow(title,row)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            for key,field in fields.items():self.settings.setValue("analysis/"+key,field.text())
            self.settings.sync()

    def open_analysis_package(self):
        folder=QFileDialog.getExistingDirectory(self,"选择本地定量交接包")
        if not folder:return
        try:
            meta=self.ssi_task(lambda:verify_handoff(folder),"正在核验交接文件…")
            engine=meta["engine"]
            if QMessageBox.question(self,"打开对应工作站",f"此交接包明确选择了 {ENGINES[engine]['name']}。启动该工作站？不会自动分析。")!=QMessageBox.StandardButton.Yes:return
            self.start_analysis_receiver(engine,folder)
        except Exception as exc:QMessageBox.warning(self,"未启动",str(exc))

    def start_analysis_receiver(self,engine,folder):
        from .analysis_launch import launch_receiver
        python=str(self.settings.value("analysis/"+engine+"/python",""))
        app=str(self.settings.value("analysis/adaptive-lab/app",""))
        if not python or (engine=="adaptive-lab" and not app):
            self.configure_analysis_engines()
            python=str(self.settings.value("analysis/"+engine+"/python",""))
            app=str(self.settings.value("analysis/adaptive-lab/app",""))
        if not python or (engine=="adaptive-lab" and not app):return
        try:
            self.ssi_task(lambda:launch_receiver(engine,python,folder,app),"正在核验交接包并启动本机工作站…")
            self.statusBar().showMessage("已发起启动请求；请在目标工作站完成映射。",6000)
        except Exception as exc:QMessageBox.warning(self,"启动失败（交接包已保留）",str(exc))

    def result_key(self):
        return archive_key(self.active_path,self.canvas.reader).replace("roi_annotations/","analysis_receipts/",1)

    def result_receipts(self):
        from .roi_archive import source_signature
        raw=self.settings.value(self.result_key(),"[]")
        return result_registry.validate_receipts(json.loads(raw),source_signature(self.active_path,self.canvas.reader),allow_detached=True)

    def save_result_receipts(self,rows):
        from .roi_archive import source_signature
        result_registry.validate_receipts(rows,source_signature(self.active_path,self.canvas.reader),allow_detached=True)
        self.settings.setValue(self.result_key(),json.dumps(rows,ensure_ascii=False,allow_nan=False))
        self.settings.sync()
        if self.settings.status()!=QSettings.Status.NoError:
            raise OSError("结果索引保存失败")

    def set_result_opacity(self):
        original=self.result_opacity
        dialog=QDialog(self);dialog.setWindowTitle("Mask显示透明度")
        layout=QVBoxLayout(dialog)
        layout.addWidget(QLabel("拖动滑条预览叠加效果；仅改变显示，不改变定量结果。"))
        row=QHBoxLayout()
        slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(0,100)
        slider.setValue(round(original*100))
        number=QLabel(f"{slider.value()}%")
        row.addWidget(slider,1);row.addWidget(number);layout.addLayout(row)
        def preview(value):
            number.setText(f"{value}%")
            self.result_opacity=value/100
            self.canvas.result_opacity=self.result_opacity
            self.canvas.update()
        slider.valueChanged.connect(preview)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            self.result_opacity=original
            self.canvas.result_opacity=original
            self.canvas.update()

    def clear_result_overlay(self):
        self.canvas.result_overlay=None
        self.canvas.update()

    def import_analysis_results(self):
        from .analysis_results import import_results
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            QMessageBox.warning(self,"不能回传","请打开原始切片并核对归档")
            return
        handoff=QFileDialog.getExistingDirectory(self,"选择原始BioSlide交接包")
        if not handoff:return
        result=QFileDialog.getExistingDirectory(self,"选择目标工作站的正式结果目录")
        if not result:return
        try:
            # No reader decoding: only metadata, output files and source identity.
            rows=self.ssi_task(lambda:import_results(handoff,result,self.active_path,c.reader,tuple(c.rois)),
                               "正在核验原始交接和分析结果…")
            new=result_registry.receipt(handoff,result,rows)
            self.save_result_receipts(result_registry.merge_receipts(self.result_receipts(),[new]))
            self.statusBar().showMessage(f"已归档 {len(rows)} 个结果视野（未自动采纳）",6000)
            self.show_analysis_results()
        except Exception as exc:QMessageBox.warning(self,"结果回传失败",str(exc))

    def show_analysis_results(self):
        from .analysis_results import load_mask
        from .roi_archive import archive_key
        from PySide6.QtWidgets import QPlainTextEdit
        c=self.canvas
        if c.reader is None or self.active_path is None:return
        try:
            receipts=self.result_receipts()
            rows,issues=self.ssi_task(lambda:result_registry.recheck(receipts,self.active_path,c.reader,tuple(c.rois)),
                                     "正在重新核验已归档结果…")
        except Exception as exc:
            QMessageBox.warning(self,"结果归档无法读取",str(exc));return
        if issues:
            QMessageBox.warning(self,"部分历史结果不可用","原索引保留，不显示未通过校验的记录：\n"+"\n".join(issues[:8]))
        if not rows:
            self.statusBar().showMessage("暂无通过校验的归档结果",5000);return
        dialog=QDialog(self)
        dialog.setWindowTitle("定量结果 · 独立引擎 / 独立运行")
        dialog.resize(820,620)
        layout=QVBoxLayout(dialog)
        hint=QLabel("结果为目标软件报告的视野级估计，不代表独立验证。不同算法定义可能不同；不自动汇总、选优或替换。Mask仅显示非零区域。")
        hint.setWordWrap(True);layout.addWidget(hint)
        pick=QComboBox();uids=sorted({row.field_id for row in rows})
        for uid in uids:
            r=next(row for row in rows if row.field_id==uid)
            pick.addItem(f"{r.group} · {r.label or uid[:12]}",uid)
        layout.addWidget(pick)
        details=QPlainTextEdit();details.setReadOnly(True);layout.addWidget(details,1)
        run=QComboBox();mask=QComboBox();layout.addWidget(run);layout.addWidget(mask)
        selected=[]
        def refresh_runs(*args):
            selected[:]=[r for r in rows if r.field_id==pick.currentData()]
            details.setPlainText("\n\n".join(f"{r.engine} | {r.algorithm} | {r.review}\n{r.run}\n"+json.dumps(r.metrics,ensure_ascii=False,indent=2) for r in selected))
            run.blockSignals(True);run.clear()
            for r in selected:run.addItem(f"{r.engine} · {Path(r.run).name}")
            run.blockSignals(False);refresh_masks()
        def refresh_masks(*args):
            mask.clear()
            i=run.currentIndex()
            if 0<=i<len(selected):mask.addItems(list(selected[i].masks))
        pick.currentIndexChanged.connect(refresh_runs);run.currentIndexChanged.connect(refresh_masks)
        def overlay():
            try:
                i=run.currentIndex()
                if not 0<=i<len(selected) or not mask.currentText():raise ValueError("请选择Mask")
                r=selected[i]
                uid=r.field_id
                index=next((j for j,roi in enumerate(c.rois) if roi.uid==uid),-1)
                if index<0:raise ValueError("ROI已不存在")
                a=load_mask(r,mask.currentText(),alpha=255)
                c.result_opacity=self.result_opacity
                h,w=a.shape[:2]
                image=QImage(a.data,w,h,a.strides[0],QImage.Format.Format_RGBA8888).copy()
                c.result_overlay=(r.roi,image)
                c.focus_roi(index);c.update();dialog.accept()
            except Exception as exc:QMessageBox.warning(dialog,"不能显示Mask",str(exc))
        button=QPushButton("定位并叠加所选Mask");button.clicked.connect(overlay);layout.addWidget(button)
        def compare():
            try:
                choices=[(r,n) for r in selected for n in r.masks]
                if len(choices)<2:raise ValueError("同一ROI需至少两份可用Mask")
                labels=[f"{j+1}. {r.engine} | {Path(r.run).name} | {n}" for j,(r,n) in enumerate(choices)]
                left,ok=QInputDialog.getItem(dialog,"左侧Mask","选择结果",labels,0,False)
                if not ok:return
                right,ok=QInputDialog.getItem(dialog,"右侧Mask","选择结果",labels,1,False)
                if not ok:return
                if left==right:raise ValueError("请选择不同结果")
                d=QDialog(dialog);d.setWindowTitle("Mask并排对照 · 不同指标不直接比较");d.resize(900,540)
                box=QHBoxLayout(d)
                from PySide6.QtGui import QPixmap
                for label in (left,right):
                    r,n=choices[labels.index(label)]
                    a=load_mask(r,n,alpha=255)
                    h,w=a.shape[:2]
                    image=QImage(a.data,w,h,a.strides[0],QImage.Format.Format_RGBA8888).copy()
                    col=QVBoxLayout();title=QLabel(label+"\n"+r.algorithm);title.setWordWrap(True);col.addWidget(title)
                    preview=QLabel();preview.setStyleSheet("background:#121820");preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    preview.setPixmap(QPixmap.fromImage(image).scaled(420,420,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.FastTransformation))
                    col.addWidget(preview,1);box.addLayout(col,1)
                d.exec()
            except Exception as exc:QMessageBox.warning(dialog,"对照失败",str(exc))
        b=QPushButton("同一ROI：并排查看两份Mask");b.clicked.connect(compare);layout.addWidget(b)
        close=QPushButton("关闭");close.clicked.connect(dialog.reject);layout.addWidget(close)
        refresh_runs();dialog.exec()

    def check_analysis_handoff(self):
        folder=QFileDialog.getExistingDirectory(self,"选择已有定量交接包")
        if not folder:
            return
        try:
            meta=self.ssi_task(lambda:verify_handoff(folder),"正在核验交接图像哈希…")
            QMessageBox.information(self,"交接文件完整",f"目标：{ENGINES[meta['engine']]['name']}；{len(meta['fields'])} 个视野。文件完整不代表算法已验证。")
        except Exception as exc:
            QMessageBox.warning(self,"交接包核验失败",str(exc))

    def analysis_handoff(self,engine):
        c=self.canvas
        if c.reader is None or self.active_path is None or not self._roi_archive_valid:
            QMessageBox.warning(self,"不能交接","请打开真实切片并先解决归档冲突")
            return
        if not self.export_preflight():return
        eligible=[(i,r) for i,r in enumerate(c.rois) if not r.legacy_source and r.angle==0]
        if not eligible:
            self.statusBar().showMessage("无可交接的无旋转新ROI",5000)
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("定量交接 · "+ENGINES[engine]["name"])
        layout=QVBoxLayout(dialog)
        hint=QLabel("仅交接原始数据，不自动运行算法。每个ROI是一个视野，独立生物学重复由你在目标软件中指定。旋转及历史保护区不可交接。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        items=QListWidget()
        for i,r in eligible:
            item=QListWidgetItem(f"ROI {i+1} · {r.group or '未分组'} · {r.label} · {r.width}×{r.height} · 已导出{r.export_count}次")
            item.setData(Qt.ItemDataRole.UserRole,i)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i==c.selected_roi else Qt.CheckState.Unchecked)
            items.addItem(item)
        layout.addWidget(items)
        all_button=QPushButton("勾选全部未导出ROI")
        all_button.clicked.connect(lambda:[items.item(i).setCheckState(Qt.CheckState.Unchecked if r.export_count else Qt.CheckState.Checked) for i,(_,r) in enumerate(eligible)])
        layout.addWidget(all_button)
        form=QFormLayout()
        mode=QComboBox()
        mode.addItem("请选择输入类型",None)
        mode.addItem("原始8/16-bit独立荧光通道","native-yx")
        mode.addItem("原始/解码RGB8明场（未调色）","decoded-rgb8")
        form.addRow("分析输入",mode)
        from .roi_archive import archive_key
        key=result_registry.index_key(self._measurement_source).replace("analysis_receipts/","roi_annotations/",1)
        old=self.export_aliases.get(key,channel_aliases(c.reader.info))
        fields=[]
        for i,name in enumerate(c.reader.info.channels):
            field=QLineEdit(old[i])
            field.setMaxLength(40)
            form.addRow(f"C{i+1:02d} · {name}",field)
            fields.append(field)
        layout.addLayout(form)
        limit=QLabel(f"单视野交接上限：{ENGINES[engine]['max_pixels']:,}像素。不自动缩小或降位深。")
        limit.setWordWrap(True)
        layout.addWidget(limit)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        selected=tuple(c.rois[items.item(i).data(Qt.ItemDataRole.UserRole)] for i in range(items.count()) if items.item(i).checkState()==Qt.CheckState.Checked)
        if not selected or mode.currentData() is None:
            QMessageBox.warning(self,"未选择","请明确选择ROI及输入类型")
            return
        if any(r.export_count for r in selected) and QMessageBox.question(self,"重复交接","包含已导出区域。请确认这是有意再次分析，不作为新增独立样本。")!=QMessageBox.StandardButton.Yes:
            return
        try:
            aliases=channel_aliases(c.reader.info,[f.text().strip() for f in fields])
            from .analysis_bridge import validate
            validate(c.reader,selected,engine,mode.currentData(),aliases)
        except ValueError as exc:
            QMessageBox.warning(self,"输入不兼容",str(exc))
            return
        parent=QFileDialog.getExistingDirectory(self,"选择交接包保存目录")
        if not parent:
            return
        from uuid import uuid4
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        target=Path(parent)/(Path(self.source).stem+"_"+engine+"_"+uuid4().hex[:12])
        source=self.active_path
        input_mode=mode.currentData()
        if not self.export_preflight():return
        expected=self._measurement_source
        reader=c.reader
        import threading
        cancel=threading.Event()
        c.external_read=True
        c.timer.stop()
        try:
            c.wait_for_read()
            run_modal_task(self,lambda:prepare_handoff(reader,selected,target,source=source,engine=engine,mode=input_mode,aliases=aliases,expected_source=expected,cancel=cancel),
                          "正在提取分析用原始ROI；不会运行算法或修改源文件。",cancel=cancel)
            self.export_aliases[key]=aliases
            if self.fluorescence_panel.isEnabled():self.fluorescence_panel.set_aliases(aliases)
            if not self.record_published_rois(selected,target):return
            result=QMessageBox.question(self,"交接包已生成",
                 f"目标：{ENGINES[engine]['name']}；{len(selected)} 个视野。\n是否启动已配置的对应工作站进行通道映射？选择否仅打开交接目录。")
            if result==QMessageBox.StandardButton.Yes:
                self.start_analysis_receiver(engine,target)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        except ExportCancelled:
            self.statusBar().showMessage("交接已取消；没有发布新交接包",6000)
        except Exception as exc:
            QMessageBox.warning(self,"交接未完成",str(exc))
        finally:
            c.external_read=False
            c.refresh()
            self.navigator.rebuild()

    def export_measurements(self):
        from .roi_measurements import write_roi_csv
        c=self.canvas
        if c.reader is None or not c.rois:
            return
        path,_=QFileDialog.getSaveFileName(self,"导出ROI几何测量","","CSV (*.csv)")
        if path:
            try:
                write_roi_csv(path,c.rois,c.reader.info,source=self.source)
                self.statusBar().showMessage("几何测量CSV已保存",5000)
            except (OSError,ValueError) as exc:
                QMessageBox.warning(self,"未导出",str(exc))

    def export_multiple_rois(self):
        c=self.canvas
        if c.reader is None or not any(not r.legacy_source for r in c.rois):
            self.statusBar().showMessage("无可导出的新ROI",4000)
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("选择批量导出ROI")
        layout=QVBoxLayout(dialog)
        layout.addWidget(QLabel("默认勾选未导出的新ROI；历史保护区不可导出。"))
        items=QListWidget()
        for i,r in enumerate(c.rois):
            if r.legacy_source:
                continue
            item=QListWidgetItem(f"ROI {i+1} · {r.group or '未分组'} · {r.label} · 已导出{r.export_count}次")
            item.setData(Qt.ItemDataRole.UserRole,i)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if r.export_count else Qt.CheckState.Checked)
            items.addItem(item)
        layout.addWidget(items)
        row=QHBoxLayout()
        for text,state in (("全选",Qt.CheckState.Checked),("全不选",Qt.CheckState.Unchecked)):
            button=QPushButton(text)
            button.clicked.connect(lambda checked=False,s=state:[items.item(i).setCheckState(s) for i in range(items.count())])
            row.addWidget(button)
        layout.addLayout(row)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        indices=[items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count()) if items.item(i).checkState()==Qt.CheckState.Checked]
        if indices:
            self.export_rois(indices,batch=True)

    def export_preflight(self):
        """All current-slide output actions share source/history/archive checks."""
        if self.fluorescence_panel.compare.isChecked():
            QMessageBox.warning(self,"请结束对比预览","取消默认窗口对比后再导出，避免把临时预览误作正式展示图。")
            return False
        self.settle_display_preview()
        c=self.canvas
        if c.reader is None or not self._roi_archive_valid or not c.history_reviewed:
            QMessageBox.warning(self,"不能导出","请先核对历史标注及归档冲突")
            return False
        if self.active_path is not None:
            self.save_roi_annotations()
            if not self._roi_archive_valid:
                QMessageBox.warning(self,"归档冲突","源文件或本机ROI归档已变化；请备份并重新核对")
                return False
        return True

    def record_published_rois(self,rois,target):
        c=self.canvas
        ids={r.uid for r in rois}
        if not ids<= {r.uid for r in c.rois}:
            QMessageBox.warning(self,"输出已保存但计数需核对",f"文件已经导出：{target}；ROI记录已变化，请核对清单。")
            return False
        c.rois=[replace(r,export_count=r.export_count+1) if r.uid in ids else r for r in c.rois]
        c.rois_changed.emit()
        c.update()
        if not self._roi_archive_valid:
            QMessageBox.warning(self,"输出已保存但计数需核对",f"文件已经导出：{target}；本机ROI计数保存失败，请保留导出清单并核对。")
            return False
        return True

    def export_roi(self):
        indices=self.canvas.selected_indices()
        if len(indices)<=1:indices=[self.canvas.selected_roi]
        self.export_rois(indices,batch=len(indices)>1)

    def export_rois(self,indices,*,batch):
        c=self.canvas
        if c.reader is None or not indices or any(not 0<=i<len(c.rois) for i in indices):
            self.statusBar().showMessage("请先选中ROI",4000)
            return
        if not self.export_preflight():return
        rois=tuple(c.rois[i] for i in indices)
        if any(r.legacy_source for r in rois):
            self.statusBar().showMessage("历史保护区不能直接作为新ROI导出",6000)
            return
        if any(r.export_count for r in rois):
            if QMessageBox.question(self,"再次导出","所选区域包含已导出ROI。仅在确需重复导出时继续。")!=QMessageBox.StandardButton.Yes:
                return
        dialog=QDialog(self)
        dialog.setWindowTitle(f"高清ROI导出 · {len(rois)} 个")
        form=QFormLayout(dialog)
        native=QCheckBox("原始位深单通道TIFF（所有通道）")
        exact=all(r.angle==0 for r in rois) and not getattr(c.reader,"pixel_semantics","").startswith("decoded-rgba")
        native.setEnabled(exact)
        native.setChecked(exact)
        display=QCheckBox("显示单通道及当前Merge/RGB")
        display.setChecked(True)
        fmt=QComboBox()
        fmt.addItems(["PNG","TIFF","JPEG"])
        scale=QCheckBox("在显示图添加比例尺")
        scale.setChecked(True)
        labels=QCheckBox("在显示图添加通道标注")
        labels.setChecked(True)
        big=QCheckBox("原始TIFF强制使用BigTIFF")
        form.addRow(native)
        form.addRow(display)
        form.addRow("显示图格式",fmt)
        form.addRow(scale)
        form.addRow(labels)
        form.addRow(big)
        naming=QComboBox()
        naming.addItem("默认：ROI编号＋通道编号","default")
        naming.addItem("实验组＋切片名＋区域名称＋ROI＋通道","group-sample-label")
        naming.addItem("切片名＋区域名称＋ROI＋通道","sample-label")
        form.addRow("文件命名",naming)
        name_example=QLabel()
        name_example.setWordWrap(True)
        def update_name_example(*args):
            mode=naming.currentData()
            if mode=="default":name_example.setText("示例：raw_C01.tif / display_Merge.png")
            else:name_example.setText(roi_name(self.source,rois[0],indices[0]+1,mode)+"_display_Merge."+fmt.currentText().lower().replace("jpeg","jpg").replace("tiff","tif"))
        naming.currentIndexChanged.connect(update_name_example)
        fmt.currentIndexChanged.connect(update_name_example)
        update_name_example();form.addRow(name_example)
        custom_scale=QCheckBox("自定义比例尺样式")
        form.addRow(custom_scale)
        scale_box=QWidget();scale_form=QFormLayout(scale_box)
        scale_form.setContentsMargins(0,0,0,0)
        position=QComboBox()
        for name,value in (("右下","bottom-right"),("左下","bottom-left"),("右上","top-right"),("左上","top-left")):position.addItem(name,value)
        color=QComboBox();color.addItem("白色","white");color.addItem("黑色","black")
        length=QComboBox()
        length.addItem("自动适配",None)
        for value in (5,10,20,25,50,100,200,250,500,1000):length.addItem(f"{value} μm",value)
        thickness=QSlider(Qt.Orientation.Horizontal);thickness.setRange(1,12);thickness.setValue(3)
        font=QSlider(Qt.Orientation.Horizontal);font.setRange(8,48);font.setValue(14)
        background=QCheckBox("添加对比色背景");background.setChecked(True)
        def labeled_slider(slider):
            row=QHBoxLayout();row.addWidget(slider,1)
            value=QLabel(str(slider.value()));slider.valueChanged.connect(lambda n:value.setText(str(n)))
            row.addWidget(value);return row
        scale_form.addRow("位置",position);scale_form.addRow("颜色",color);scale_form.addRow("长度",length)
        scale_form.addRow("线宽 (px)",labeled_slider(thickness));scale_form.addRow("字号 (px)",labeled_slider(font))
        scale_form.addRow(background);form.addRow(scale_box);scale_box.hide()
        custom_scale.toggled.connect(scale_box.setVisible)
        scale.toggled.connect(custom_scale.setEnabled)
        def current_scale_style():
            if not (scale.isChecked() and custom_scale.isChecked()):return None
            return ScaleStyle(position.currentData(),color.currentData(),thickness.value(),font.value(),length.currentData(),background.isChecked())
        warning=QLabel("批次包含旋转ROI或解码RGB时，原始通道导出不可用；请选择单独的无旋转原始ROI批次。显示图最大1600万像素。自定义名称仅用于导出，不改变原始通道。")
        warning.setWordWrap(True)
        form.addRow(warning)
        from .roi_archive import archive_key
        alias_key=result_registry.index_key(self._measurement_source).replace("analysis_receipts/","roi_annotations/",1) if self.active_path else None
        previous=self.export_aliases.get(alias_key,channel_aliases(c.reader.info))
        fields=[]
        for i,name in enumerate(c.reader.info.channels):
            box=QLineEdit(previous[i])
            box.setMaxLength(40)
            fields.append(box)
            form.addRow(f"C{i+1:02d} · {name}",box)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        preview_row=QHBoxLayout()
        preview_roi=QComboBox()
        for i,r in zip(indices,rois):preview_roi.addItem(f"ROI {i+1} · {r.width}×{r.height}")
        preview_channel=QComboBox()
        for name,*_ in display_specs(c.reader.info,c.fluorescence,c.channels):
            preview_channel.addItem(name)
        preview_channel.setCurrentIndex(preview_channel.count()-1)
        preview=QPushButton("生成真实预览…")
        preview.setToolTip("读取所选ROI并按当前导出设置渲染；不写文件、不计入导出次数")
        preview.clicked.connect(lambda:self.preview_roi_export(dialog,rois[preview_roi.currentIndex()],
            preview_channel.currentText(),tuple(f.text().strip() for f in fields),scale.isChecked(),labels.isChecked(),current_scale_style()))
        preview_row.addWidget(preview_roi,1);preview_row.addWidget(preview_channel);preview_row.addWidget(preview)
        form.insertRow(form.rowCount()-1,"显示图预览",preview_row)
        preview.setEnabled(display.isChecked())
        display.toggled.connect(preview.setEnabled)
        if dialog.exec()!=QDialog.DialogCode.Accepted or not (native.isChecked() or display.isChecked()):
            return
        try:
            aliases=channel_aliases(c.reader.info,tuple(f.text().strip() for f in fields))
        except ValueError as exc:
            QMessageBox.warning(self,"名称无效",str(exc))
            return
        self.export_aliases[alias_key]=aliases
        if self.fluorescence_panel.isEnabled():self.fluorescence_panel.set_aliases(aliases)
        parent=QFileDialog.getExistingDirectory(self,"选择导出文件夹")
        if not parent:
            return
        stem=Path(self.source).stem or "slide"
        target=Path(parent)/(f"{stem}_ROI_batch" if batch else f"{stem}_ROI_{indices[0]+1:03d}_{rois[0].uid[:8]}")
        if target.exists():
            from uuid import uuid4
            target=target.with_name(target.name+"_"+uuid4().hex[:12])
        if not self.export_preflight():return
        import threading
        cancel=threading.Event()
        completed=[0]
        def progress_update(done,total):
            completed[0]=done
        options=dict(source=self.source,expected_source=self._measurement_source,native=native.isChecked(),display=display.isChecked(),fmt=fmt.currentText().lower(),
             scale=scale.isChecked(),labels=labels.isChecked(),bigtiff=big.isChecked(),styles=c.fluorescence,
             brightfield=c.brightfield,channels=c.channels,cancel=cancel,aliases=aliases,scale_style=current_scale_style(),naming=naming.currentData())
        reader=c.reader
        c.external_read=True
        c.timer.stop()
        try:
            c.wait_for_read()
            def work():
                if batch:return export_batch(reader,rois,target,progress=progress_update,**options)
                return export_bundle(reader,rois[0],target,roi_index=indices[0]+1,**options)
            run_modal_task(self,work,"正在导出ROI；不会修改原文件。",cancel=cancel,
                           progress=lambda:f"正在导出 {completed[0]}/{len(rois)} 个ROI")
            if self.record_published_rois(rois,target):
                QMessageBox.information(self,"导出完成",str(target))
        except ExportCancelled:
            self.statusBar().showMessage("导出已取消；没有发布新图片",6000)
        except Exception as exc:
            QMessageBox.warning(self,"导出未完成",str(exc))
        finally:
            c.external_read=False
            c.refresh()
            self.navigator.rebuild()


    def preview_roi_export(self,parent,roi,name,aliases,scale,labels,scale_style=None):
        c=self.canvas
        if c.reader is None or c.external_read:return
        import threading
        cancel=threading.Event()
        c.external_read=True;c.timer.stop()
        try:
            c.wait_for_read()
            reader=c.reader
            options=dict(styles=c.fluorescence,channels=c.channels,brightfield=c.brightfield,aliases=aliases,scale=scale,labels=labels,cancel=cancel,scale_style=scale_style)
            image,bar=run_modal_task(parent,lambda:preview_display(reader,roi,name,**options),"正在读取并渲染所选ROI预览；不写入文件。",cancel=cancel)
            # Full-resolution render uses the same export routine; only the on-screen
            # pixmap is reduced. No JPEG round-trip is represented by this preview.
            data=np.ascontiguousarray(np.asarray(image.convert("RGB")))
            h,w=data.shape[:2]
            pix=QPixmap.fromImage(QImage(data.data,w,h,data.strides[0],QImage.Format.Format_RGB888).copy())
            dialog=QDialog(parent);dialog.setWindowTitle(f"导出预览 · {name}")
            layout=QVBoxLayout(dialog)
            note=QLabel(f"输出 {w} × {h} px · "+(f"标尺 {bar['length_um']:g} μm" if bar else "无标尺")+" · 屏幕缩放预览，未编码/保存")
            note.setWordWrap(True);layout.addWidget(note)
            view=QLabel();view.setAlignment(Qt.AlignmentFlag.AlignCenter)
            view.setPixmap(pix.scaled(QSize(900,600),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            layout.addWidget(view)
            close=QPushButton("返回导出设置");close.clicked.connect(dialog.accept);layout.addWidget(close)
            dialog.exec()
        except ExportCancelled:
            self.statusBar().showMessage("预览已取消",3000)
        except Exception as exc:
            QMessageBox.warning(parent,"无法预览",str(exc))
        finally:
            c.external_read=False;c.refresh();self.navigator.rebuild()

    def edit_channel_aliases(self):
        c=self.canvas
        if c.reader is None or not self.fluorescence_panel.isEnabled():return
        key=result_registry.index_key(self._measurement_source).replace("analysis_receipts/","roi_annotations/",1) if self.active_path and self._measurement_source is not None else None
        current=self.export_aliases.get(key,channel_aliases(c.reader.info))
        dialog=QDialog(self);dialog.setWindowTitle("通道显示与导出名称")
        form=QFormLayout(dialog);hint=QLabel("名称仅用于当前会话显示和导出命名；保留原始通道、顺序、位深及匹配规则。")
        hint.setWordWrap(True);form.addRow(hint)
        fields=[]
        for i,name in enumerate(c.reader.info.channels):
            field=QLineEdit(current[i]);field.setMaxLength(40);fields.append(field)
            form.addRow(f"C{i+1:02d} · {name}",field)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        try:aliases=channel_aliases(c.reader.info,tuple(f.text().strip() for f in fields))
        except ValueError as exc:QMessageBox.warning(self,"名称无效",str(exc));return
        self.export_aliases[key]=aliases
        self.fluorescence_panel.set_aliases(aliases)

    def settle_display_preview(self):
        # Do not let a pending preview become a stale export or saved view.
        if self.canvas.reader is None:return
        p=self.fluorescence_panel
        if p._preview_timer.isActive():p.apply_slider_window()
        b=self.brightfield_panel
        if b._preview_timer.isActive():b.apply()

    def current_recipe(self):
        self.settle_display_preview()
        r=self.canvas.reader
        if r is None:
            return None
        if self.canvas.fluorescence is not None:
            # Default-window comparison is temporary, never persist it as a recipe.
            styles=self.fluorescence_panel.styles if self.fluorescence_panel.compare.isChecked() else self.canvas.fluorescence
            return make_recipe(r.info,"fluorescence",styles)
        if self.canvas.brightfield is not None and self.canvas.channels==(0,1,2):
            return make_recipe(r.info,"brightfield",self.canvas.brightfield)
        return None

    def apply_recipe(self,record):
        if self.fluorescence_panel.lock.isChecked() or self.fluorescence_panel.compare.isChecked():
            raise ValueError("请先解锁调色参数并结束默认窗口对比")
        if self.canvas.reader is None:
            raise ValueError("请先打开切片")
        kind,style=parse_recipe(record,self.canvas.reader.info)
        if kind=="fluorescence":
            if not self.fluorescence_panel.isEnabled():
                raise ValueError("当前切片不支持荧光模式")
            self.fluorescence_panel.restore_styles(style,True)
        else:
            if not self.brightfield_panel.isEnabled():
                raise ValueError("当前切片不支持明场RGB模式")
            self.brightfield_panel.restore(style,True)

    def export_recipe(self):
        import json
        record=self.current_recipe()
        if record is None:
            self.statusBar().showMessage("请先启用并应用调色模式",5000)
            return
        path,_=QFileDialog.getSaveFileName(self,"保存调色方案","","JSON (*.json)")
        if path:
            try:
                Path(path).write_text(json.dumps(record,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
                self.remember_recent_recipe(path,record)
            except (OSError,ValueError) as exc:
                QMessageBox.warning(self,"保存失败",str(exc))

    def import_recipe(self):
        import json
        path,_=QFileDialog.getOpenFileName(self,"导入调色方案","","JSON (*.json)")
        if path:
            try:
                with open(path,"rb") as f:
                    raw=f.read(256*1024+1)
                if len(raw)>256*1024:
                    raise ValueError("调色方案超过大小限制")
                record=json.loads(raw)
                self.apply_recipe(record)
                self.remember_recent_recipe(path,record)
            except (OSError,ValueError,TypeError,KeyError) as exc:
                QMessageBox.warning(self,"方案不兼容",str(exc))

    def remember_recent_recipe(self,path,record):
        key=str(Path(path).resolve())
        self.recent_color_recipes.pop(key,None)
        self.recent_color_recipes[key]=record
        while len(self.recent_color_recipes)>8:self.recent_color_recipes.pop(next(iter(self.recent_color_recipes)))

    def choose_recent_recipe(self):
        if not self.recent_color_recipes:
            self.statusBar().showMessage("本次会话尚未保存或导入调色方案",5000);return
        paths=list(reversed(self.recent_color_recipes))
        selected,ok=QInputDialog.getItem(self,"最近调色方案","选择本次会话已核对的方案",paths,0,False)
        if ok:
            try:self.apply_recipe(self.recent_color_recipes[selected])
            except (ValueError,TypeError,KeyError) as exc:QMessageBox.warning(self,"方案不兼容",str(exc))

    def remember_display_lock(self,locked):
        if self.active_path is None:return
        if locked:self.locked_display_paths.add(self.active_path)
        else:self.locked_display_paths.discard(self.active_path)

    def queue_batch(self,*,lock=False):
        record=self.current_recipe()
        if record is None:
            return 0
        for path in self.file_paths:
            if path!=self.active_path:
                self.batch_pending[path]=record
                if lock:self.batch_lock_pending.add(path)
                else:self.batch_lock_pending.discard(path)
        return len(self.batch_pending)

    def sync_batch(self):
        if self.current_recipe() is None:
            self.statusBar().showMessage("请先启用并应用调色模式",5000)
            return
        if QMessageBox.question(self,"同步调色","将当前固定参数同步到列表内其他切片；打开时核对通道、顺序和位深。请确认采集条件一致。")==QMessageBox.StandardButton.Yes:
            count=self.queue_batch()
            self.statusBar().showMessage(f"{count} 张切片待打开时同步",5000)

    def sync_and_lock_batch(self):
        if self.active_path is None or self.canvas.fluorescence is None:
            self.statusBar().showMessage("请先打开真实切片并启用荧光调色",5000);return
        if self.fluorescence_panel.compare.isChecked():return
        if QMessageBox.question(self,"同步并锁定","将当前荧光参数同步到现有列表；仅通道、顺序和位深兼容的切片应用并锁定。请先确认采集条件一致。")!=QMessageBox.StandardButton.Yes:return
        count=self.queue_batch(lock=True)
        self.fluorescence_panel.lock.setChecked(True)
        self.statusBar().showMessage(f"当前参数已锁定；{count} 张切片待打开时核对并锁定",5000)

    def clear_batch(self):
        self.batch_pending.clear()
        self.batch_lock_pending.clear()
        self.statusBar().showMessage("已清除待同步任务",4000)

    def load_preferences(self):
        keys={name:str(self.settings.value("keys/"+name,key)) for name,key in DEFAULT_KEYS.items()}
        if not self.apply_shortcuts(keys):
            self.apply_shortcuts(DEFAULT_KEYS)
        self.canvas.pan_button=(Qt.MouseButton.MiddleButton if self.settings.value("pan_button","left")=="middle" else Qt.MouseButton.LeftButton)
        self.canvas.wheel_inverted=self.settings.value("wheel_inverted",False,type=bool)

    def apply_shortcuts(self,keys):
        sequences={name:QKeySequence(keys.get(name,""),QKeySequence.SequenceFormat.PortableText)
                   for name in self.shortcut_actions}
        used=[s.toString(QKeySequence.SequenceFormat.PortableText) for s in sequences.values() if not s.isEmpty()]
        if len(used)!=len(set(used)):
            return False
        for name,seq in sequences.items():
            self.shortcut_actions[name].setShortcut(seq)
        return True

    def edit_preferences(self):
        dialog=QDialog(self)
        dialog.setWindowTitle("快捷键与鼠标设置")
        layout=QFormLayout(dialog)
        editors={}
        for name,action in self.shortcut_actions.items():
            edit=QKeySequenceEdit(action.shortcut())
            edit.setMaximumSequenceLength(1)
            editors[name]=edit
            layout.addRow(name,edit)
        pan=QComboBox()
        pan.addItems(["左键拖动","中键拖动"])
        pan.setCurrentIndex(int(self.canvas.pan_button==Qt.MouseButton.MiddleButton))
        layout.addRow("平移",pan)
        reverse=QCheckBox("反转滚轮缩放方向")
        reverse.setChecked(self.canvas.wheel_inverted)
        layout.addRow(reverse)
        remember=QCheckBox("跨重启保存已打开切片的视野（仅本机，包含本地路径）")
        remember.setChecked(self.remember_views)
        layout.addRow(remember)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel|QDialogButtonBox.StandardButton.RestoreDefaults)
        layout.addRow(buttons)
        def reset():
            for name,edit in editors.items():
                edit.setKeySequence(QKeySequence(DEFAULT_KEYS[name]))
            pan.setCurrentIndex(0)
            reverse.setChecked(False)
            remember.setChecked(False)
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(reset)
        buttons.rejected.connect(dialog.reject)
        def accept():
            keys={name:edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText) for name,edit in editors.items()}
            if not self.apply_shortcuts(keys):
                QMessageBox.warning(dialog,"快捷键冲突","请为不同操作设置不同快捷键。")
                return
            for name,key in keys.items():
                self.settings.setValue("keys/"+name,key)
            self.settings.setValue("pan_button","middle" if pan.currentIndex() else "left")
            self.settings.setValue("wheel_inverted",reverse.isChecked())
            self.remember_views=remember.isChecked()
            self.settings.setValue("remember_views",self.remember_views)
            if not self.remember_views:
                self.settings.remove("views")
            self.settings.sync()
            self.load_preferences()
            dialog.accept()
        buttons.accepted.connect(accept)
        dialog.exec()

    def save_active_view(self):
        if self.active_path is None or self.canvas.reader is None:
            return
        state=self.canvas.view_state()
        self.states[self.active_path]=state
        self.display_states[self.active_path]=self.current_recipe()
        self.save_roi_annotations()
        self.reviewed_export_paths.discard(self.active_path)
        if self._roi_archive_valid and self.active_path not in self.project_pending:
            try:
                from .roi_archive import source_signature
                if source_signature(self.active_path,self.canvas.reader)!=self._measurement_source:
                    raise ValueError("源文件已变化")
                self.project_snapshots[self.active_path]=project.capture(self.active_path,self.canvas.reader,self.canvas.rois,state,self.canvas.devicePixelRatioF(),self.display_states[self.active_path])
                if self.canvas.history_reviewed:self.reviewed_export_paths.add(self.active_path)
            except (OSError,ValueError,TypeError):
                self.statusBar().showMessage("项目快照保存失败",5000)
        if self.remember_views:
            import hashlib,json
            key=hashlib.sha256(self.active_path.encode("utf-8")).hexdigest()
            try:
                record=encode_view(self.active_path,self.canvas.reader,state,self.canvas.devicePixelRatioF())
                self.settings.setValue("views/"+key,json.dumps(record,ensure_ascii=False))
                self.settings.sync()
            except (OSError,ValueError,TypeError):
                self.statusBar().showMessage("无法保存当前切片视野",4000)

    def save_roi_annotations(self):
        if self._restoring_rois or self.active_path is None or self.canvas.reader is None:
            return
        if not self._roi_archive_valid:
            self.roi_panel.archive_note.setText("已有归档无法读取，未覆盖。请保留本地设置并检查。")
            return
        try:
            from .roi_archive import source_signature
            if source_signature(self.active_path,self.canvas.reader)!=self._measurement_source:
                self._roi_archive_valid=False
                raise ValueError("源文件已变化，禁止覆盖ROI归档")
            key=archive_key(self.active_path,self.canvas.reader)
            record=encode_archive(self.active_path,self.canvas.reader,self.canvas.rois)
            self.settings.sync()
            if self.settings.value(key)!=self._roi_saved_raw:
                raise ValueError("ROI归档已被另一窗口或外部程序修改")
            raw=json.dumps(record,ensure_ascii=False,allow_nan=False)
            self.settings.setValue(key,raw)
            self.settings.sync()
            if self.settings.status()!=QSettings.Status.NoError:
                raise OSError("local settings write failed")
            self._roi_saved_raw=raw
            identity=getattr(self,'_olyvia_identity',None)
            if identity is not None:
                # A second source-independent recovery slot is allowed only when
                # selected-stack geometry and all companion-file stats still match.
                if olyvia.pixel_identity(self.active_path,self.canvas.reader,self._olyvia_meta)!=identity:
                    raise ValueError('VSI 配套像素文件发生变化，未更新恢复快照')
                self.settings.setValue(olyvia.snapshot_key(self.active_path,self.canvas.reader),
                    json.dumps({'identity':identity,'rois':[asdict(r) for r in self.canvas.rois]},ensure_ascii=False))
                self.settings.sync()
            self.roi_panel.archive_note.setText(f"已自动保存 {len(self.canvas.rois)} 个ROI至本机")
        except (OSError,ValueError,TypeError) as exc:
            self._roi_archive_valid=False
            self.roi_panel.archive_note.setText("ROI保存失败，已禁止继续覆盖："+str(exc))

    def restore_roi_annotations(self,path,reader):
        self._roi_archive_valid=True
        self._roi_saved_raw=None
        if path is None:
            self.roi_panel.archive_note.setText("演示图：ROI仅本次会话有效")
            return
        try:
            self.settings.sync()
            raw=self.settings.value(archive_key(path,reader))
            self._roi_saved_raw=raw
            if raw is not None:
                self.canvas.rois=decode_archive(path,reader,json.loads(raw))
            else:
                from .vendor_bundle import MULTIFILE
                recovered=False
                if Path(path).suffix.lower()=='.vsi' and getattr(self,'_olyvia_identity',None) is not None:
                    snapshot=self.settings.value(olyvia.snapshot_key(path,reader))
                    if snapshot is not None:
                        self.canvas.rois=olyvia.recover(json.loads(snapshot),self._olyvia_identity,reader.info)
                        self._olyvia_recovered=True
                        recovered=True
                if Path(path).suffix.lower() in MULTIFILE|{".mrxs"}:
                    # A changed companion directory or a legacy signature must never
                    # silently turn a slide with annotations into an empty archive.
                    for key in self.settings.allKeys():
                        if key.startswith("roi_annotations/"):
                            rec=json.loads(self.settings.value(key))
                            old_source=rec.get('source',{})
                            same_scene=all(old_source.get(k)==getattr(reader,k,None) for k in ('series','z','t'))
                            if not recovered and same_scene and old_source.get("path")==str(Path(path).resolve()):
                                raise ValueError("发现旧多文件切片归档或配套数据变化；请备份并人工核对，禁止自动覆盖")
                old=project.legacy_tiff_archive(path,reader,self.settings)
                if old is not None:
                    self.canvas.rois=old
            self.roi_panel.archive_note.setText(f"已恢复 {len(self.canvas.rois)} 个ROI；自动保存已启用")
        except (OSError,ValueError,TypeError,KeyError) as exc:
            self._roi_archive_valid=False
            self.roi_panel.archive_note.setText("ROI归档读取失败，禁止覆盖："+str(exc))

    def saved_view(self,path,reader):
        if not self.remember_views or path is None:
            return None
        import hashlib,json
        key=hashlib.sha256(path.encode("utf-8")).hexdigest()
        try:
            value=self.settings.value("views/"+key)
            if not value:
                return None
            data=decode_view(path,reader,json.loads(value),self.canvas.devicePixelRatioF())
            if data is None:
                return None
            x,y,zoom,angle,channels,fx,fy=data
            return (QPointF(x,y),zoom,angle,channels,fx,fy)
        except (OSError,ValueError,TypeError,KeyError):
            return None

    def objective(self):
        return objective_value(getattr(self.canvas.reader,"objective_power",None))

    def set_magnification(self,value):
        obj=self.objective()
        if obj is None:
            return False
        try:
            physical_zoom=optical_to_zoom(value,obj)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc),5000)
            self.sync_magnification(force=True)
            return False
        desired=physical_zoom/self.canvas.devicePixelRatioF()
        self.zoom_center(desired/self.canvas.zoom)
        self.sync_magnification(force=True)
        return True

    def apply_magnification(self):
        value=self.mag_box.text().strip().rstrip("xX×").strip()
        self.set_magnification(value)

    def sync_magnification(self,force=False):
        obj=self.objective()
        self.mag_box.setEnabled(obj is not None)
        for value,action in self.mag_actions:
            action.setEnabled(obj is not None and ZOOM_MIN<=value/obj<=ZOOM_MAX)
        if obj is None:
            self.mag_box.clear()
            self.mag_note.setText("无物镜元数据；使用百分比缩放")
            return
        value=zoom_to_optical(self.canvas.zoom*self.canvas.devicePixelRatioF(),obj)
        if force or not self.mag_box.hasFocus() or not self.mag_box.isModified():
            text=f"{value:.10g}"
            if self.mag_box.text()!=text:self.mag_box.setText(text)
        note=f"原始物镜 {obj:g}× · "+("数字放大" if value>obj else "等效显示倍率")
        if self.mag_note.text()!=note:self.mag_note.setText(note)

    def apply_zoom_slider(self,value):
        if self.canvas.reader is not None:
            wanted=10**(value/100)/self.canvas.devicePixelRatioF()
            self.zoom_center(wanted/self.canvas.zoom)

    def apply_zoom(self):
        if self.canvas.reader is not None:
            wanted=self.zoom_box.value()/100/self.canvas.devicePixelRatioF()
            self.zoom_center(wanted/self.canvas.zoom)

    def zoom_center(self,factor):
        self.canvas.zoom_at(factor,QPointF(self.canvas.width()/2,self.canvas.height()/2))

    def attach(self,reader,source,*,path_key=None):
        self._saiviewer_timer.stop()
        self._saiviewer_sidecar=None
        self._saiviewer_seen_stat=None
        self._saiviewer_blocked=False
        self._saiviewer_waiting=False
        self.save_active_view()
        self.source=str(source)
        self.active_path=path_key
        self.save_vsi_action.setEnabled(bool(path_key and Path(path_key).suffix.lower()=='.vsi'))
        self._olyvia_meta=None
        self._olyvia_identity=None
        self._olyvia_recovered=False
        self._olyvia_error=None
        if path_key and Path(path_key).suffix.lower()=='.vsi':
            try:
                self._olyvia_meta=olyvia.load(path_key,reader)
                self._olyvia_identity=olyvia.pixel_identity(path_key,reader,self._olyvia_meta)
            except (ValueError,OSError,UnicodeError) as exc:
                self._olyvia_error=str(exc)
        self._restoring_rois=True
        try:
            self.canvas.set_reader(reader)
            self.roi_panel.reset_new_group()
            self.roi_panel.transform_toggle.setChecked(False)
            self.canvas.allow_overlap_once=False
            self.restore_roi_annotations(path_key,reader)
            self.restore_measurements(path_key,reader)
            self.restore_project_entry(path_key,reader)
            self.canvas.rois_changed.emit()
        finally:
            self._restoring_rois=False
        if self._roi_archive_valid:self.save_measurements()
        self.roi_panel.mode.setCurrentIndex(0)
        self.roi_panel.apply()
        self.scan_history(path_key)
        if self._roi_archive_valid and self.canvas.rois:
            self.save_roi_annotations()
        state=self.states.get(path_key) or self.saved_view(path_key,reader)
        if state is not None:
            try:
                self.canvas.restore_state(state)
            except ValueError:
                self.canvas.set_channels((0,))
                self.canvas.reset_orientation()
                self.canvas.fit()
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
        self.channel_box.setEnabled(True)
        names=tuple(n.lower() for n in reader.info.channels)
        allowed=names[:3]!=("red","green","blue") and not getattr(reader,"pixel_semantics","").startswith("decoded-rgba")
        self.fluorescence_panel.configure(reader.info.channels,reader.info.dtype,allowed)
        if allowed and path_key and self._measurement_source is not None:
            key=result_registry.index_key(self._measurement_source).replace("analysis_receipts/","roi_annotations/",1)
            if key in self.export_aliases:self.fluorescence_panel.set_aliases(self.export_aliases[key])
        self.brightfield_panel.restore(BrightfieldStyle(),False,emit=False)
        self.brightfield_panel.setEnabled(names[:3]==("red","green","blue") and self.canvas.channels==(0,1,2))
        lock_on_open=path_key in self.batch_lock_pending or path_key in self.locked_display_paths
        self.batch_lock_pending.discard(path_key)
        record=self.batch_pending.pop(path_key,None) or self.display_states.get(path_key)
        recipe_error=None
        self.fluorescence_panel.source_styles=None
        self.fluorescence_panel.source_display.setEnabled(False)
        if allowed and path_key and Path(path_key).suffix.lower()=='.vsi':
            try:
                styles=olyvia.display_styles(path_key,reader,self._olyvia_meta)
                if styles is not None:
                    self.fluorescence_panel.source_styles=styles
                    self.fluorescence_panel.source_display.setEnabled(True)
                    if record is None:self.fluorescence_panel.restore_styles(styles,True)
                if record is None:self.brighten_all_channels()
            except (ValueError,OSError,UnicodeError) as exc:
                self.fluorescence_panel.note.setText('未能读取 VSI 显示参数：'+str(exc)+'；可点击全部通道自动提亮。')
        if record is not None:
            try:
                self.apply_recipe(record)
                if lock_on_open and self.fluorescence_panel.mode.isChecked():self.fluorescence_panel.lock.setChecked(True)
            except (ValueError,TypeError,KeyError) as exc:
                self.locked_display_paths.discard(path_key)
                recipe_error=str(exc)
        self.angle_box.blockSignals(True)
        self.angle_box.setValue(self.canvas.angle)
        self.angle_box.blockSignals(False)
        self.navigator.rebuild()
        self.sync_magnification(force=True)
        self.update_status()
        if recipe_error:
            self.statusBar().showMessage("未应用调色方案："+recipe_error,8000)

        if path_key and self._roi_archive_valid and (Path(path_key).parent/"SaiviewerSetting").is_dir():
            self._saiviewer_timer.start()
            self.saiviewer_auto_sync_tick()

    def saiviewer_auto_sync_tick(self):
        """Poll SaiViewer's sidecar and safely append new BioSlide ROIs."""
        c=self.canvas
        if self._saiviewer_busy or c.reader is None or not self.active_path or not self._roi_archive_valid:
            return
        if c.history_preview:return
        if self._saiviewer_sidecar is None:
            try:self._saiviewer_sidecar=saiviewer.locate_sidecar(self.active_path)
            except (OSError,ValueError):return
        sidecar=self._saiviewer_sidecar
        try:
            try:
                stat=sidecar["tracepoints"].stat()
                current=(stat.st_size,stat.st_mtime_ns)
            except FileNotFoundError:
                current=(0,0)
            if current!=self._saiviewer_seen_stat:
                self._saiviewer_busy=True
                try:
                    rows,issues,sidecar,_=saiviewer.read_tracepoints(self.active_path,c.reader.info)
                    merged=saiviewer.merge_reviewed(c.rois,rows,c.reader.info)
                    added=len(merged)-len(c.rois)
                    old_by_uid={r.uid:r for r in c.rois}
                    updated=sum(r.uid in old_by_uid and r!=old_by_uid[r.uid] for r in merged)
                    self._saiviewer_sidecar=sidecar
                    self._saiviewer_seen_stat=current
                    self._saiviewer_blocked=False
                    protected_elsewhere=any(r.legacy_source and not r.legacy_source.startswith("SaiViewer:") for r in merged)
                    if not issues and not getattr(self,"_history_candidates",()) and not c.history_preview and not protected_elsewhere:
                        c.history_reviewed=True
                    if added or updated:
                        c.rois=merged
                        c.rois_changed.emit()
                    if updated:
                        self.roi_panel.history_note.setText(f"SaiViewer 自动更新了 {updated} 个已有 ROI 的位置或名称。")
                        self.statusBar().showMessage(f"SaiViewer 自动更新：{updated} 个已有 ROI。",8000)
                    if issues:
                        c.history_reviewed=False
                        self.roi_panel.history_note.setText(
                            f"SaiViewer 自动同步：导入 {added} 个新 ROI；{len(issues)} 项需要检查。\n"+
                            "\n".join(issues[:8]))
                    elif added:
                        self.roi_panel.history_note.setText(
                            f"SaiViewer 自动导入了 {added} 个新 ROI；坐标与图像指纹已核验。")
                    if added or issues:
                        self.statusBar().showMessage(f"SaiViewer 自动导入：新增 {added} 个 ROI；请检查历史状态。",8000)
                except ValueError as exc:
                    self._saiviewer_seen_stat=current
                    self._saiviewer_blocked=True
                    c.history_reviewed=False
                    self.roi_panel.history_note.setText("SaiViewer 自动同步遇到标注冲突；未覆盖任何 ROI："+str(exc))
                    self.statusBar().showMessage("SaiViewer ROI 有冲突；已暂停自动写回，请检查 ROI 面板。",10000)
                    return
                finally:
                    self._saiviewer_busy=False
            if self._saiviewer_blocked or not c.history_reviewed or c.history_preview:
                return
            pending=[r for r in c.rois if not r.legacy_source and not r.export_count]
            if not pending:return
            self._saiviewer_busy=True
            try:
                result=saiviewer.write_new_rois(self.active_path,c.reader.info,tuple(c.rois),confirmed=True)
            finally:
                self._saiviewer_busy=False
            for uid in result["bioslide_uids"]:c.mark_exported(uid)
            try:
                stat=sidecar["tracepoints"].stat();self._saiviewer_seen_stat=(stat.st_size,stat.st_mtime_ns)
            except OSError:pass
            self._saiviewer_waiting=False
            self.roi_panel.history_note.setText(
                f"SaiViewer 自动同步完成：写入 {len(result['added_ids'])} 个 ROI。备份数：{len(result['backup_paths'])}。"
                "请在 SaiViewer 下次打开该切片时核对。")
            self.statusBar().showMessage(f"SaiViewer 自动写入完成：新增 {len(result['added_ids'])} 个 ROI。",8000)
        except RuntimeError as exc:
            if "Close SaiViewer" in str(exc):
                if not self._saiviewer_waiting:
                    self.statusBar().showMessage("BioSlide ROI 已排队；关闭 SaiViewer 后会自动写入并备份。",8000)
                self._saiviewer_waiting=True
                return
            self._saiviewer_blocked=True
            self.roi_panel.history_note.setText("SaiViewer 自动同步已暂停；没有覆盖标注："+str(exc))
        except (OSError,ValueError,TypeError) as exc:
            self._saiviewer_blocked=True
            self.roi_panel.history_note.setText("SaiViewer 自动同步已暂停；没有覆盖标注："+str(exc))

    def demo(self):
        if self.canvas.external_read:return
        self.attach(SyntheticReader(width=4096,height=3072),"合成数据（非真实组织）")

    def apply_brightfield(self,style):
        if self.canvas.reader is None:
            return
        # A queued preview must not reapply RGB color settings after a channel switch.
        if self.canvas.channels!=(0,1,2) or self.canvas.fluorescence is not None:
            return
        self.canvas.set_brightfield(style)
        self.navigator.rebuild()

    def apply_fluorescence(self,styles):
        if self.canvas.reader is not None:
            self.channel_box.setEnabled(styles is None)
            self.canvas.set_fluorescence(styles)
            self.navigator.rebuild()

    def brighten_all_channels(self):
        c=self.canvas
        panel=self.fluorescence_panel
        if c.reader is None or c.external_read or not panel.isEnabled() or panel.lock.isChecked() or panel.compare.isChecked():
            return
        c.external_read=True
        c.timer.stop()
        try:
            c.wait_for_read()
            styles=run_modal_task(self,lambda:auto_display_styles(c.reader),'正在采样并提亮全部荧光通道；原始像素不变…')
            # Retain user colors and visibility when changing only display windows.
            styles=tuple(replace(s,color=old.color,enabled=old.enabled) for s,old in zip(styles,panel.styles,strict=True))
            panel.restore_styles(styles,True)
            panel.note.setText('已按固定网格采样提亮全部通道；显示调整不改变原始像素或定量结果。')
        except Exception as exc:
            panel.sample_note.setText('自动提亮失败，保留原显示：'+str(exc))
        finally:
            c.external_read=False
            c.refresh()
            self.navigator.rebuild()

    def restore_vsi_display(self):
        panel=self.fluorescence_panel
        if panel.lock.isChecked() or panel.compare.isChecked():return
        styles=getattr(panel,'source_styles',None)
        if styles:
            panel.restore_styles(styles,True)
            panel.note.setText('已恢复 VSI 中保存的显示窗口、Gamma 和伪彩色；可能与 OlyVIA 未保存的当前调色不同。')

    def channel_changed(self,index):
        if index>=0 and self.canvas.reader is not None:
            self.canvas.set_channels(self.channel_box.itemData(index))
            names=tuple(n.lower() for n in self.canvas.reader.info.channels)
            self.brightfield_panel.setEnabled(names[:3]==("red","green","blue") and self.canvas.channels==(0,1,2))
            self.canvas.set_brightfield(self.brightfield_panel.style() if self.brightfield_panel.isEnabled() and self.brightfield_panel.mode.isChecked() else None)
            self.navigator.rebuild()

    def update_status(self):
        r=self.canvas.reader
        if r is None:
            return
        self.sync_magnification()
        self.zoom_box.blockSignals(True)
        if not self.zoom_box.hasFocus():
            self.zoom_box.setValue(self.canvas.zoom*self.canvas.devicePixelRatioF()*100)
        self.zoom_box.blockSignals(False)
        self.angle_box.blockSignals(True)
        self.angle_box.setValue(self.canvas.angle)
        self.angle_box.blockSignals(False)
        if hasattr(self,"rotation_slider"):
            # Use the useful slide-specific zoom range instead of spending most
            # of the slider travel below a fit-to-window view.
            level0=r.info.levels[0]
            dpr=self.canvas.devicePixelRatioF()
            fit=min(self.canvas.width()/level0.width,self.canvas.height()/level0.height)*dpr
            lower=max(ZOOM_MIN,min(fit*.35,self.canvas.zoom*dpr))
            old=self.zoom_slider.blockSignals(True)
            self.zoom_slider.setMinimum(math.floor(100*math.log10(lower)))
            self.zoom_slider.blockSignals(old)
            for slider,value in ((self.rotation_slider,round(self.canvas.angle*10)),
                                 (self.zoom_slider,round(100*math.log10(self.canvas.zoom*self.canvas.devicePixelRatioF())))):
                old=slider.blockSignals(True)
                slider.setEnabled(True)
                slider.setValue(value)
                slider.blockSignals(old)
        i=r.info
        lv=i.levels[0]
        details=(f"{Path(self.source).name}\n\n格式：{i.source_format}\n"
            f"原始尺寸：{lv.width:,} × {lv.height:,}\n层级：{len(i.levels)}\n"
            f"数据类型：{i.dtype}\n通道：{', '.join(i.channels)}\n"
            f"X μm/px：{i.pixel_size_x_um if i.pixel_size_x_um is not None else '未知'}\n"
            f"Y μm/px：{i.pixel_size_y_um if i.pixel_size_y_um is not None else '未知'}\n\n"
            "当前为8-bit显示预览，不作为荧光定量数据。")
        if self.details.text()!=details:self.details.setText(details)
        if not self.canvas.message:
            self.statusBar().showMessage(f"显示 {self.canvas.zoom*self.canvas.devicePixelRatioF()*100:.1f}%"
                f"  |  Level {self.canvas.level}  |  待加载 {len(self.canvas.pending)}"
                f"  |  缓存 {self.canvas.cache.used_bytes/1024**2:.1f} MiB")

    def open_dialog(self):
        suffixes=" ".join("*"+x for x in sorted(BIOFORMATS|OPENSLIDE|TIFF))
        paths,_=QFileDialog.getOpenFileNames(self,"打开扫描切片","",f"扫描切片 ({suffixes});;全部文件 (*)")
        self.add_paths(paths,activate=True)

    def open_folder(self):
        folder=QFileDialog.getExistingDirectory(self,"打开切片文件夹")
        if folder:
            self.add_paths([folder],activate=True)

    def add_paths(self,paths,*,activate=False):
        accepted=[]
        for raw in paths:
            root=Path(raw)
            # Immediate children only; vendor sidecar directories are not traversed.
            candidates=sorted(root.iterdir()) if root.is_dir() else [root]
            for path in candidates:
                if not path.is_file() or path.suffix.lower() not in BIOFORMATS|OPENSLIDE|TIFF:
                    continue
                key=str(path.resolve())
                if key not in self.file_paths:
                    self.file_paths.add(key)
                    item=QListWidgetItem(path.name)
                    item.setToolTip(key)
                    item.setData(Qt.ItemDataRole.UserRole,key)
                    self.files.addItem(item)
                accepted.append(key)
        if activate and accepted:
            self.open_path(accepted[0])
        return accepted

    def open_path(self,path):
        if self.canvas.external_read:
            self.statusBar().showMessage("正在读取或导出，请先完成当前操作",5000);return
        try:
            path=str(Path(path).resolve())
            if path==self.active_path:
                return
            backend=select_backend(path)
            pending=self.project_pending.get(path)
            if pending is not None and pending["archive"] is not None:
                sig=pending["archive"]["source"]
                options={}
                if backend=="bioformats":
                    if not self.jar:
                        jar,_=QFileDialog.getOpenFileName(self,"选择 Bio-Formats JAR","","JAR (*.jar)")
                        if not jar:
                            return
                        self.jar=jar
                    if any(sig.get(k) is None for k in ("series","z","t")):
                        raise ValueError("项目缺少场景索引，不能自动恢复")
                    options=dict(jar=self.jar,series=sig["series"],z=sig["z"],t=sig["t"])
                elif backend=="tiled-tiff" and sig.get("series") is not None:
                    options={"series":sig["series"]}
                else:
                    self.file_options.pop(path,None)
                if options or backend=="openslide":
                    self.file_options[path]=options
            if path in self.file_options:
                self.attach(open_slide(path,backend=backend,**self.file_options[path]),path,path_key=path)
                self.highlight_path(path)
                return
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
            reader=open_slide(path,backend=backend,**kwargs)
            self.add_paths([path])
            self.attach(reader,path,path_key=path)
            self.file_options[path]=kwargs
            self.highlight_path(path)
        except Exception as exc:
            QMessageBox.warning(self,"无法打开切片",str(exc))

    def highlight_path(self,path):
        for i in range(self.files.count()):
            if self.files.item(i).data(Qt.ItemDataRole.UserRole)==path:
                self.files.setCurrentRow(i)
                break
        self.refresh_current_slide_summary()

    def dragEnterEvent(self,event):
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self,event):
        paths=[u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        try:
            self.add_paths(paths,activate=True)
            event.acceptProposedAction()
        except OSError as exc:
            QMessageBox.warning(self,"无法读取文件夹",str(exc))

    def closeEvent(self,event):
        if self.canvas.external_read:
            event.ignore()
            self.statusBar().showMessage("请先完成或取消当前读取操作",5000);return
        if self.fullscreen_action.isChecked():self.fullscreen_action.setChecked(False)
        self.return_floating_navigator()
        self.save_workspace_preferences()
        self.recovery_timer.stop()
        self.autosave_project(closing=True)
        self.save_active_view()
        self.fluorescence_panel._preview_timer.stop()
        self.fluorescence_panel.auto_pending=False
        self.brightfield_panel._preview_timer.stop()
        self._slide_list_timer.stop()
        self._restoring_rois=True
        self.canvas.shutdown()
        self.sync_magnification(force=True)
        self.navigator.rebuild()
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
