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
    canvas.timer.stop()
    for _ in range(200):
        if not canvas.pending:
            break
        canvas.load_next()
    assert not canvas.pending
    assert not canvas.message


def test_preview_fixed_range():
    a=np.array([[[0,32768,65535]]],dtype=np.uint16)
    out=preview_rgb(a)
    assert out.shape==(1,3,3)
    assert out[0,:,0].tolist()==[0,128,255]
    assert a[0,0,1]==32768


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
