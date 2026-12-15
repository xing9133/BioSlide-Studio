"""Modal worker ownership: cancellation is cooperative, never closes a live reader."""
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton

class TaskDialog(QDialog):
    def __init__(self,parent,future,message,cancel=None,progress=None):
        super().__init__(parent)
        self.future=future
        self.cancel=cancel
        self.progress_text=progress
        self.setWindowTitle("正在处理")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint,False)
        layout=QVBoxLayout(self)
        self.note=QLabel(message)
        self.note.setWordWrap(True)
        self.note.setMinimumWidth(300)
        layout.addWidget(self.note)
        self.stop=QPushButton("取消")
        self.stop.setAutoDefault(False)
        self.stop.setEnabled(cancel is not None)
        self.stop.clicked.connect(self.request_cancel)
        if cancel is not None:layout.addWidget(self.stop)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(50)

    def request_cancel(self):
        if self.cancel is not None and not self.future.done():
            self.cancel.set()
            self.stop.setEnabled(False)
            self.note.setText("取消中；等待当前读取安全结束…")

    def reject(self):
        if self.future.done():super().reject()
        else:self.request_cancel()

    def accept(self):
        if self.future.done():super().accept()

    def closeEvent(self,event):
        if self.future.done():super().closeEvent(event)
        else:
            self.request_cancel()
            event.ignore()

    def poll(self):
        if self.future.done():self.accept()
        elif self.progress_text is not None and not (self.cancel is not None and self.cancel.is_set()):
            self.note.setText(self.progress_text())

def run_modal_task(parent,fn,message,*,cancel=None,progress=None):
    """fn runs on a single worker; progress callback executes only on UI thread.
    Return a late successful publication as success even if cancellation was requested.
    Caller must suspend any active decoder before entering and restore it afterwards.
    """
    with ThreadPoolExecutor(max_workers=1,thread_name_prefix="bioslide-task") as pool:
        future=pool.submit(fn)
        dialog=TaskDialog(parent,future,message,cancel,progress)
        try:
            dialog.exec()
            return future.result()
        finally:
            dialog.timer.stop()
            dialog.deleteLater()
