"""Background jobs and modal progress feedback."""

from __future__ import annotations

import time
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .theme import COLORS


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str, str)
    progress = Signal(str, int, int, str)
    stage = Signal(str)


class Worker(QRunnable):
    def __init__(self, fn: Callable[..., Any], *args: Any, pass_progress: bool = False, **kwargs: Any):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.pass_progress = pass_progress
        self.signals = WorkerSignals()
        # Keep the Python wrapper alive until the queued result has been
        # delivered; auto-deletion of QRunnables can invalidate signals early.
        self.setAutoDelete(False)

    @Slot()
    def run(self) -> None:
        try:
            if self.pass_progress:
                result = self.fn(self.signals.progress.emit, *self.args, **self.kwargs)
            else:
                result = self.fn(*self.args, **self.kwargs)
        except Exception as exc:  # noqa: BLE001 - surfaced in the GUI
            try:
                self.signals.failed.emit(str(exc), traceback.format_exc())
            except RuntimeError:
                pass
        else:
            try:
                self.signals.finished.emit(result)
            except RuntimeError:
                # The window was closed while the scan was still running.
                pass


class TaskRunner(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self._active = 0
        self._workers: dict[int, Worker] = {}

    @property
    def busy(self) -> bool:
        return self._active > 0

    def submit(
        self,
        fn: Callable[..., Any],
        *,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str, str], None] | None = None,
        on_progress: Callable[[str, int, int, str], None] | None = None,
        pass_progress: bool = False,
    ) -> Worker:
        worker = Worker(fn, pass_progress=pass_progress)
        self._active += 1
        self._workers[id(worker)] = worker

        def release() -> None:
            self._workers.pop(id(worker), None)

        def done(result: Any) -> None:
            self._active = max(0, self._active - 1)
            try:
                if on_done:
                    on_done(result)
            finally:
                release()

        def failed(message: str, details: str) -> None:
            self._active = max(0, self._active - 1)
            try:
                if on_error:
                    on_error(message, details)
            finally:
                release()

        worker.signals.finished.connect(done)
        worker.signals.failed.connect(failed)
        if on_progress:
            worker.signals.progress.connect(on_progress)
        self.pool.start(worker)
        return worker


class ProgressDialog(QDialog):
    def __init__(
        self,
        title: str,
        message: str = "Working…",
        parent: QWidget | None = None,
        *,
        cancellable: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(540)
        self.setMinimumHeight(190)
        self._started = time.monotonic()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        self.title = QLabel(title)
        self.title.setObjectName("dialogTitle")
        layout.addWidget(self.title)
        self.message = QLabel(message)
        self.message.setWordWrap(True)
        self.message.setStyleSheet(f"color: {COLORS['text_dim']};")
        layout.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        layout.addWidget(self.bar)
        self.detail = QLabel("Preparing…")
        self.detail.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.elapsed = QLabel("0s")
        from PySide6.QtCore import Qt as _Qt

        self.elapsed.setAlignment(_Qt.AlignmentFlag.AlignRight)
        self.elapsed.setStyleSheet(f"color: {COLORS['muted']}; font-size: 8.5pt;")
        layout.addWidget(self.elapsed)
        self.buttons = QDialogButtonBox()
        self.close_button = QPushButton("Close")
        self.close_button.setProperty("variant", "ghost")
        self.close_button.setEnabled(False)
        self.close_button.clicked.connect(self.accept)
        self.buttons.addButton(self.close_button, QDialogButtonBox.ButtonRole.RejectRole)
        layout.addWidget(self.buttons)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(250)
        self._success = False

    @Slot()
    def _tick(self) -> None:
        elapsed = int(time.monotonic() - self._started)
        self.elapsed.setText(f"{elapsed}s")

    def update_progress(self, stage: str, current: int, total: int, detail: str) -> None:
        self.bar.setRange(0, max(0, total))
        self.bar.setValue(min(current, total) if total else 0)
        stage_names = {
            "scan": "Scanning system",
            "configs": "Scanning configuration",
            "collect": "Collecting files",
            "store": "Storing new data",
            "database": "Writing snapshot",
            "restore": "Restoring files",
            "export": "Exporting archive",
            "verify": "Verifying objects",
            "done": "Finishing",
        }
        self.message.setText(stage_names.get(stage, stage.title()))
        if detail:
            self.detail.setText(detail[:180])
        if total <= 0:
            self.bar.setRange(0, 0)
        self._success = stage in ("done", "restore", "export", "verify")

    def mark_done(self, text: str = "Finished.") -> None:
        self._timer.stop()
        self._success = True
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.message.setText(text)
        self.close_button.setText("Done")
        self.close_button.setEnabled(True)
        self.close_button.setDefault(True)
        self.close_button.setProperty("variant", "primary")
        self.close_button.style().unpolish(self.close_button)
        self.close_button.style().polish(self.close_button)

    def mark_failed(self, message: str, details: str = "") -> None:
        self._timer.stop()
        self._success = False
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.message.setText(message)
        self.detail.setText((details or "")[:500])
        self.message.setStyleSheet(f"color: {COLORS['red']}; font-weight: 600;")
        self.close_button.setText("Close")
        self.close_button.setEnabled(True)
        self.close_button.setDefault(True)

    def closeEvent(self, event):  # noqa: N802
        if self._success or self.close_button.isEnabled():
            self._timer.stop()
            super().closeEvent(event)
        else:
            event.ignore()

    def accept(self) -> None:  # type: ignore[override]
        self._timer.stop()
        super().accept()


def run_with_progress(
    parent: QWidget | None,
    title: str,
    message: str,
    fn: Callable[[Callable[[str, int, int, str], None]], Any],
    *,
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[str, str], None] | None = None,
    task_runner: TaskRunner | None = None,
) -> Any:
    """Run *fn(progress)* modally with a progress dialog."""
    runner = task_runner or TaskRunner(parent)
    dialog = ProgressDialog(title, message, parent)
    result_box: dict[str, Any] = {}

    def done(result: Any) -> None:
        result_box["result"] = result
        dialog.mark_done("Finished.")
        if on_done:
            on_done(result)

    def failed(error: str, details: str) -> None:
        result_box["error"] = error
        dialog.mark_failed(error, details)
        if on_error:
            on_error(error, details)

    runner.submit(
        fn,
        on_done=done,
        on_error=failed,
        on_progress=dialog.update_progress,
        pass_progress=True,
    )
    dialog.exec()
    if "result" in result_box:
        return result_box["result"]
    return None
