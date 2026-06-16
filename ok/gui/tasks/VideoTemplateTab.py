import json
import os
import time

import cv2
from PySide6.QtCore import QObject, QPoint, QRunnable, QRect, QThreadPool, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QIntValidator, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CheckBox,
    FluentIcon,
    LineEdit,
    MessageBox,
    PrimaryPushButton,
    PushButton,
    SearchLineEdit,
)

from ok import og
from ok.gui.util.Alert import alert_error, alert_info
from ok.gui.video_template.ocr_processor import OcrCancelled, VideoTemplateOcrProcessor
from ok.gui.video_template.recorder import VideoTemplateRecorder
from ok.gui.video_template.store import (
    ANNOTATION_STATUS_CONFIRMED,
    ANNOTATION_STATUS_DRAFT,
    FRAME_STATUS_DISCARDED,
    FRAME_STATUS_SELECTED,
    VideoTemplatePackage,
    VideoTemplateStore,
)
from ok.util.logger import Logger


logger = Logger.get_logger(__name__)


FRAME_ROLE = Qt.UserRole + 1
PACKAGE_ROLE = Qt.UserRole + 2


def frame_to_pixmap(frame):
    if frame is None:
        return QPixmap()
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    height, width, channels = rgb.shape
    image = QImage(rgb.data, width, height, channels * width, QImage.Format_RGB888)
    return QPixmap.fromImage(image.copy())


def format_seconds(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def draw_outlined_text(painter, x, y, text):
    painter.save()
    font = painter.font()
    if font.pointSize() > 0:
        font.setPointSize(font.pointSize() * 2)
    elif font.pixelSize() > 0:
        font.setPixelSize(font.pixelSize() * 2)
    painter.setFont(font)
    outline = QColor(0, 0, 0, 220)
    fill = QColor(0, 220, 255)
    painter.setPen(QPen(outline, 4))
    for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2), (-2, 2), (2, -2)]:
        painter.drawText(x + dx, y + dy, text)
    painter.setPen(QPen(fill, 1))
    painter.drawText(x, y, text)
    painter.restore()


def draw_outlined_rect(painter, x, y, width, height, color, inner_width=2):
    painter.save()
    painter.setPen(QPen(QColor(0, 0, 0, 230), inner_width + 4))
    painter.drawRect(int(x), int(y), int(width), int(height))
    painter.setPen(QPen(color, inner_width))
    painter.drawRect(int(x), int(y), int(width), int(height))
    painter.restore()


class TimelineWidget(QWidget):
    seek_requested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0
        self.current_time = 0
        self.events = []
        self.setMinimumHeight(54)
        self.setMouseTracking(True)

    def set_data(self, duration, events, current_time=0):
        self.duration = max(0, float(duration or 0))
        self.events = list(events or [])
        self.current_time = max(0, float(current_time or 0))
        self.update()

    def set_current_time(self, current_time):
        self.current_time = max(0, float(current_time or 0))
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = self.width()
        center_y = self.height() // 2
        painter.setPen(QPen(QColor(150, 150, 150), 2))
        painter.drawLine(8, center_y, width - 8, center_y)

        for item in self.events:
            x = self._x_for_time(item_time(item), width)
            color = QColor(0, 120, 212) if item.get("type") == "click" else QColor(230, 126, 34)
            painter.setBrush(color)
            painter.setPen(QPen(color.darker(120), 1))
            if item.get("type") == "drag":
                painter.drawRect(x - 4, center_y - 10, 8, 20)
                end_x = self._x_for_time(float(item.get("end_time", item.get("time", 0)) or 0), width)
                painter.setPen(QPen(color, 2, Qt.DashLine))
                painter.drawLine(x, center_y - 15, end_x, center_y - 15)
            else:
                painter.drawEllipse(x - 5, center_y - 5, 10, 10)

        current_x = self._x_for_time(self.current_time, width)
        painter.setPen(QPen(QColor(220, 20, 60), 2))
        painter.drawLine(current_x, 8, current_x, self.height() - 8)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.duration > 0:
            self.seek_requested.emit(self._time_for_x(event.position().x()))

    def mouseMoveEvent(self, event):
        nearest = self._nearest_event(event.position().x())
        if nearest:
            self.setToolTip(event_tooltip(nearest))
        else:
            self.setToolTip("")

    def _x_for_time(self, seconds, width):
        if self.duration <= 0:
            return 8
        return int(8 + max(0, min(1, seconds / self.duration)) * max(1, width - 16))

    def _time_for_x(self, x):
        if self.duration <= 0:
            return 0
        ratio = max(0, min(1, (x - 8) / max(1, self.width() - 16)))
        return ratio * self.duration

    def _nearest_event(self, x):
        if not self.events or self.duration <= 0:
            return None
        best = None
        best_distance = 9999
        for event in self.events:
            event_x = self._x_for_time(item_time(event), self.width())
            distance = abs(event_x - x)
            if distance < best_distance:
                best = event
                best_distance = distance
        return best if best_distance <= 12 else None


def item_time(event):
    return float(event.get("time", 0) or 0)


def event_tooltip(event):
    if event.get("type") == "drag":
        return (
            f"drag {format_seconds(event.get('time'))}-{format_seconds(event.get('end_time'))}\n"
            f"from ({event.get('from_x', 0):.3f}, {event.get('from_y', 0):.3f}) "
            f"to ({event.get('to_x', 0):.3f}, {event.get('to_y', 0):.3f})"
        )
    return f"click {format_seconds(event.get('time'))}\n({event.get('x', 0):.3f}, {event.get('y', 0):.3f})"


class OcrWorkerSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(list)
    failed = Signal(str)


class OcrWorker(QRunnable):
    def __init__(self, package, mode, seconds=0):
        super().__init__()
        self.package = package
        self.mode = mode
        self.seconds = seconds
        self.cancel_requested = False
        self.signals = OcrWorkerSignals()

    def run(self):
        processor = VideoTemplateOcrProcessor(self.package)

        def progress(done, total, message):
            if self.cancel_requested:
                raise OcrCancelled()
            self.signals.progress.emit(done, total, message)

        try:
            if self.mode == "all":
                result = processor.process_all_operation_frames(progress=progress)
            else:
                result = processor.process_current_frame(self.seconds, progress=progress)
            self.signals.finished.emit(result)
        except OcrCancelled:
            self.signals.failed.emit("OCR 已取消")
        except Exception as e:
            logger.error(f"video template OCR failed: {e}")
            self.signals.failed.emit(str(e))


class PreviewMatchSignals(QObject):
    finished = Signal(int, list)
    failed = Signal(int, str)


class PreviewMatchWorker(QRunnable):
    def __init__(self, seq, feature_set, frame, selected_names=None, target_height=0, max_names=40):
        super().__init__()
        self.seq = seq
        self.feature_set = feature_set
        self.frame = frame
        self.selected_names = selected_names
        self.target_height = target_height
        self.max_names = max_names
        self.signals = PreviewMatchSignals()

    def run(self):
        try:
            names = self.selected_names
            if names is None:
                if hasattr(self.feature_set, "template_names"):
                    names = list(self.feature_set.template_names())
                else:
                    names = list(getattr(self.feature_set, "feature_dict", {}).keys())
                if not names:
                    self.feature_set.process_data()
                    if hasattr(self.feature_set, "template_names"):
                        names = list(self.feature_set.template_names())
                    else:
                        names = list(getattr(self.feature_set, "feature_dict", {}).keys())
            names = [name for name in names if name][:self.max_names]
            if not names:
                self.signals.finished.emit(self.seq, [])
                return
            boxes = self.feature_set.find_feature(
                self.frame,
                names,
                limit=1,
                target_height=self.target_height,
            )
            self.signals.finished.emit(self.seq, boxes or [])
        except Exception as e:
            logger.debug(f"template preview matching failed: {e}")
            self.signals.failed.emit(self.seq, str(e))


class AnnotationVideoLabel(QLabel):
    annotation_created = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source_pixmap = QPixmap()
        self.ocr_boxes = []
        self.annotation_boxes = []
        self.drag_start = None
        self.drag_current = None
        self.setAlignment(Qt.AlignCenter)
        self.setMouseTracking(True)

    def set_frame_pixmap(self, pixmap, ocr_boxes=None, annotation_boxes=None):
        self.source_pixmap = QPixmap(pixmap)
        self.ocr_boxes = list(ocr_boxes or [])
        self.annotation_boxes = list(annotation_boxes or [])
        self.refresh_display()

    def set_annotation_boxes(self, annotation_boxes):
        self.annotation_boxes = list(annotation_boxes or [])
        self.refresh_display()

    def refresh_display(self):
        if self.source_pixmap.isNull():
            self.clear()
            return
        pixmap = QPixmap(self.source_pixmap)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(220, 45, 45), 2))
        for box in self.ocr_boxes:
            self._draw_bbox(painter, box.get("bbox") or [], QColor(255, 80, 80), 2)
        for box in self.annotation_boxes:
            self._draw_bbox(painter, box.get("bbox") or [], QColor(50, 220, 120), 3)
            self._draw_label(painter, box.get("label"), box.get("bbox") or [])
        if self.drag_start is not None and self.drag_current is not None:
            painter.setPen(QPen(QColor(30, 160, 90), 2, Qt.DashLine))
            painter.drawRect(QRect(self.drag_start, self.drag_current).normalized())
        painter.end()
        self.setPixmap(pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_display()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.source_pixmap.isNull():
            point = self.widget_to_image_point(event.position().toPoint())
            if point is not None:
                self.drag_start = point
                self.drag_current = point
                self.refresh_display()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_start is not None:
            point = self.widget_to_image_point(event.position().toPoint())
            if point is not None:
                self.drag_current = point
                self.refresh_display()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.drag_start is not None:
            end = self.widget_to_image_point(event.position().toPoint())
            start = self.drag_start
            self.drag_start = None
            self.drag_current = None
            if end is not None:
                rect = QRect(start, end).normalized()
                if rect.width() >= 4 and rect.height() >= 4:
                    self.annotation_created.emit({
                        "bbox": [rect.x(), rect.y(), rect.width(), rect.height()],
                    })
            self.refresh_display()
        super().mouseReleaseEvent(event)

    def widget_to_image_point(self, point):
        if self.source_pixmap.isNull():
            return None
        image_size = self.source_pixmap.size()
        scaled = image_size.scaled(self.size(), Qt.KeepAspectRatio)
        offset_x = (self.width() - scaled.width()) / 2
        offset_y = (self.height() - scaled.height()) / 2
        if not (offset_x <= point.x() <= offset_x + scaled.width()):
            return None
        if not (offset_y <= point.y() <= offset_y + scaled.height()):
            return None
        x = round((point.x() - offset_x) * image_size.width() / max(1, scaled.width()))
        y = round((point.y() - offset_y) * image_size.height() / max(1, scaled.height()))
        return QPoint(
            max(0, min(image_size.width() - 1, x)),
            max(0, min(image_size.height() - 1, y)),
        )

    @staticmethod
    def _draw_bbox(painter, bbox, color, width):
        if len(bbox) == 4:
            draw_outlined_rect(painter, bbox[0], bbox[1], bbox[2], bbox[3], color, width)

    @staticmethod
    def _draw_label(painter, text, bbox):
        if not text or len(bbox) != 4:
            return
        draw_outlined_text(painter, int(bbox[0]), max(14, int(bbox[1]) - 5), str(text))


class RecordVideoTemplatePage(QWidget):
    package_created = Signal()

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.recorder = VideoTemplateRecorder(store=store)
        self.preview_match_boxes = []
        self.preview_match_worker = None
        self.preview_match_seq = 0
        self.last_preview_match_at = 0
        self.preview_timer = QTimer(self)
        self.preview_timer.timeout.connect(self.update_preview)
        self.record_timer = QTimer(self)
        self.record_timer.timeout.connect(self.update_record_status)
        self.init_ui()
        self.update_preview_timer()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        toolbar = QHBoxLayout()
        self.start_btn = PrimaryPushButton(FluentIcon.PLAY, self.tr("开始录制"))
        self.start_btn.clicked.connect(self.start_recording)
        toolbar.addWidget(self.start_btn)
        self.stop_btn = PushButton(FluentIcon.PAUSE, self.tr("停止录制"))
        self.stop_btn.clicked.connect(self.stop_recording)
        self.stop_btn.setEnabled(False)
        toolbar.addWidget(self.stop_btn)
        self.duration_label = BodyLabel(self.tr("时长 00:00"))
        toolbar.addWidget(self.duration_label)
        self.event_count_label = BodyLabel(self.tr("事件 0"))
        toolbar.addWidget(self.event_count_label)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        settings = QHBoxLayout()
        self.show_all_templates_check = CheckBox(self.tr("显示全部已标注模板"))
        self.selected_templates_check = CheckBox(self.tr("只显示勾选模板"))
        self.selected_templates_edit = LineEdit()
        self.selected_templates_edit.setPlaceholderText(self.tr("模板名，逗号分隔"))
        self.selected_templates_edit.setEnabled(False)
        self.selected_templates_check.toggled.connect(self.selected_templates_edit.setEnabled)
        self.preview_fps_edit = LineEdit()
        self.preview_fps_edit.setValidator(QIntValidator(1, 30, self.preview_fps_edit))
        self.preview_fps_edit.setText("8")
        self.preview_fps_edit.setFixedWidth(72)
        self.preview_fps_edit.textChanged.connect(self.update_preview_timer)
        self.preview_resolution_edit = LineEdit()
        self.preview_resolution_edit.setValidator(QIntValidator(25, 100, self.preview_resolution_edit))
        self.preview_resolution_edit.setText("50")
        self.preview_resolution_edit.setFixedWidth(72)
        settings.addWidget(self.show_all_templates_check)
        settings.addWidget(self.selected_templates_check)
        settings.addWidget(self.selected_templates_edit, 1)
        settings.addWidget(BodyLabel(self.tr("预览帧率")))
        settings.addWidget(self.preview_fps_edit)
        settings.addWidget(BodyLabel("FPS"))
        settings.addWidget(BodyLabel(self.tr("识别分辨率")))
        settings.addWidget(self.preview_resolution_edit)
        settings.addWidget(BodyLabel("%"))
        settings.addStretch(1)
        layout.addLayout(settings)

        self.preview_label = QLabel()
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumHeight(420)
        self.preview_label.setFrameShape(QFrame.StyledPanel)
        self.preview_label.setStyleSheet("QLabel { background: rgba(0, 0, 0, 0.05); border-radius: 6px; }")
        layout.addWidget(self.preview_label, 1)

        self.hint_label = BodyLabel(self.tr("录屏页只采集事实：干净视频、click/drag 事件和录制元信息。"))
        layout.addWidget(self.hint_label)

    def start_recording(self):
        try:
            settings = {
                "show_all_templates": self.show_all_templates_check.isChecked(),
                "selected_templates_only": self.selected_templates_check.isChecked(),
                "preview_fps": self.preview_fps(),
                "preview_recognition_resolution_percent": self.preview_resolution_percent(),
            }
            self.recorder.start(preview_settings=settings)
            self.start_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)
            self.record_timer.start(500)
            alert_info(self.tr("录屏模板录制已开始"))
        except Exception as e:
            alert_error(self.tr("开始录制失败: {e}").format(e=e))

    def stop_recording(self):
        try:
            package = self.recorder.stop()
            self.record_timer.stop()
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            self.update_record_status()
            if package is not None:
                alert_info(self.tr("录屏模板包已生成: {name}").format(name=package.session_id))
                self.package_created.emit()
        except Exception as e:
            alert_error(self.tr("停止录制失败: {e}").format(e=e))

    def update_record_status(self):
        self.duration_label.setText(self.tr("时长 {time}").format(time=format_seconds(self.recorder.elapsed_seconds())))
        self.event_count_label.setText(self.tr("事件 {count}").format(count=self.recorder.event_count()))

    def update_preview_timer(self, value=None):
        self.preview_timer.start(max(1, round(1000 / self.preview_fps())))

    def preview_fps(self):
        return max(1, min(30, self._int_from_edit(self.preview_fps_edit, 8)))

    def preview_resolution_percent(self):
        return max(25, min(100, self._int_from_edit(self.preview_resolution_edit, 50)))

    def preview_target_height(self, frame):
        if frame is None:
            return 0
        percent = self.preview_resolution_percent()
        if percent >= 100:
            return 0
        return max(1, round(frame.shape[0] * percent / 100))

    @staticmethod
    def _int_from_edit(edit, default):
        text = edit.text().strip()
        if not text:
            return default
        try:
            return int(text)
        except ValueError:
            return default

    def update_preview(self):
        try:
            capture_method = getattr(og.device_manager, "capture_method", None)
            frame = capture_method.get_frame() if capture_method is not None else None
            if frame is None:
                return
            pixmap = frame_to_pixmap(frame)
            self.schedule_template_preview_match(frame)
            self.draw_template_preview_boxes(pixmap)
            if not pixmap.isNull():
                self.preview_label.setPixmap(
                    pixmap.scaled(self.preview_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                )
        except Exception:
            pass

    def schedule_template_preview_match(self, frame):
        if not self.show_all_templates_check.isChecked() and not self.selected_templates_check.isChecked():
            self.preview_match_boxes = []
            return
        if self.preview_match_worker is not None:
            return
        now = time.time()
        if now - self.last_preview_match_at < 1:
            return
        feature_set = getattr(getattr(og, "executor", None), "feature_set", None)
        if feature_set is None:
            self.preview_match_boxes = []
            return
        self.last_preview_match_at = now
        self.preview_match_seq += 1
        worker = PreviewMatchWorker(
            self.preview_match_seq,
            feature_set,
            frame.copy(),
            selected_names=self.selected_preview_template_names(),
            target_height=self.preview_target_height(frame),
        )
        worker.signals.finished.connect(self.on_preview_match_finished)
        worker.signals.failed.connect(self.on_preview_match_failed)
        self.preview_match_worker = worker
        QThreadPool.globalInstance().start(worker)

    def selected_preview_template_names(self):
        if self.selected_templates_check.isChecked():
            text = self.selected_templates_edit.text().strip()
            return [name.strip() for name in text.replace("，", ",").split(",") if name.strip()]
        return None

    def on_preview_match_finished(self, seq, boxes):
        if seq == self.preview_match_seq:
            if self.show_all_templates_check.isChecked() or self.selected_templates_check.isChecked():
                self.preview_match_boxes = boxes or []
        self.preview_match_worker = None

    def on_preview_match_failed(self, seq, message):
        if seq == self.preview_match_seq:
            self.preview_match_boxes = []
        self.preview_match_worker = None

    def draw_template_preview_boxes(self, pixmap):
        if pixmap.isNull() or not self.preview_match_boxes:
            return
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        for box in self.preview_match_boxes:
            draw_outlined_rect(painter, box.x, box.y, box.width, box.height, QColor(0, 170, 255), 2)
            name = str(getattr(box, "name", "") or "")
            confidence = max(0, min(100, round(float(getattr(box, "confidence", 0) or 0) * 100)))
            label = f"{name} {confidence}%" if name else f"{confidence}%"
            if label:
                draw_outlined_text(painter, int(box.x), max(14, int(box.y) - 5), label)
        painter.end()


class EditVideoTemplatePage(QWidget):
    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.current_package: VideoTemplatePackage | None = None
        self.current_frame = None
        self.current_frame_item = None
        self.video = None
        self.duration = 0
        self.events = []
        self.ocr_worker = None
        self.play_timer = QTimer(self)
        self.play_timer.timeout.connect(self.advance_video)
        self.init_ui()
        self.refresh_packages()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_package_list())
        self.stack.addWidget(self._build_editor())

    def _build_package_list(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        self.search_box = SearchLineEdit()
        self.search_box.setPlaceholderText(self.tr("搜索录屏包..."))
        self.search_box.textChanged.connect(self.refresh_packages)
        toolbar.addWidget(self.search_box, 1)
        refresh_btn = PushButton(FluentIcon.SYNC, self.tr("刷新"))
        refresh_btn.clicked.connect(self.refresh_packages)
        toolbar.addWidget(refresh_btn)
        open_btn = PrimaryPushButton(FluentIcon.PLAY, self.tr("打开录屏包"))
        open_btn.clicked.connect(self.open_selected_package)
        toolbar.addWidget(open_btn)
        layout.addLayout(toolbar)

        self.package_table = QTableWidget(0, 7)
        self.package_table.setHorizontalHeaderLabels([
            self.tr("录制时间"),
            self.tr("时长"),
            self.tr("事件数"),
            self.tr("OCR 状态"),
            self.tr("标注状态"),
            self.tr("导出状态"),
            self.tr("包状态"),
        ])
        self.package_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.package_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.package_table.doubleClicked.connect(self.open_selected_package)
        self.package_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.package_table, 1)
        return page

    def _build_editor(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        back_btn = PushButton(FluentIcon.LEFT_ARROW, self.tr("返回列表"))
        back_btn.clicked.connect(self.back_to_list)
        toolbar.addWidget(back_btn)
        self.ocr_all_btn = PrimaryPushButton(FluentIcon.SEARCH, self.tr("对所有操作帧进行 OCR 加工"))
        self.ocr_all_btn.clicked.connect(self.ocr_all_operation_frames)
        toolbar.addWidget(self.ocr_all_btn)
        self.ocr_current_btn = PushButton(FluentIcon.CAMERA, self.tr("对当前帧进行 OCR 加工"))
        self.ocr_current_btn.clicked.connect(self.ocr_current_frame)
        toolbar.addWidget(self.ocr_current_btn)
        self.export_btn = PushButton(FluentIcon.SAVE, self.tr("导出确认结果"))
        self.export_btn.clicked.connect(self.export_confirmed)
        toolbar.addWidget(self.export_btn)
        self.cancel_btn = PushButton(FluentIcon.CANCEL, self.tr("取消耗时操作"))
        self.cancel_btn.clicked.connect(self.cancel_worker)
        self.cancel_btn.setVisible(False)
        toolbar.addWidget(self.cancel_btn)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        progress_row = QHBoxLayout()
        self.progress_label = BodyLabel("")
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        progress_row.addWidget(self.progress_label)
        progress_row.addWidget(self.progress_bar, 1)
        layout.addLayout(progress_row)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_keyframe_panel())
        splitter.addWidget(self._build_video_panel())
        splitter.addWidget(self._build_detail_panel())
        splitter.setSizes([260, 620, 320])
        layout.addWidget(splitter, 1)
        return page

    def _build_keyframe_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(BodyLabel(self.tr("已 OCR 关键帧")))
        self.keyframe_list = QListWidget()
        self.keyframe_list.setIconSize(QPixmap(160, 90).size())
        self.keyframe_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.keyframe_list.currentItemChanged.connect(self.on_keyframe_selected)
        layout.addWidget(self.keyframe_list, 1)
        batch_row = QHBoxLayout()
        select_btn = PushButton(FluentIcon.ADD, self.tr("批量挑选"))
        select_btn.clicked.connect(lambda: self.bulk_update_selected_frames(FRAME_STATUS_SELECTED))
        batch_row.addWidget(select_btn)
        discard_btn = PushButton(FluentIcon.DELETE, self.tr("批量丢弃"))
        discard_btn.clicked.connect(lambda: self.bulk_update_selected_frames(FRAME_STATUS_DISCARDED))
        batch_row.addWidget(discard_btn)
        layout.addLayout(batch_row)
        return panel

    def _build_video_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.video_label = AnnotationVideoLabel()
        self.video_label.annotation_created.connect(self.add_annotation_box)
        self.video_label.setMinimumHeight(420)
        self.video_label.setFrameShape(QFrame.StyledPanel)
        self.video_label.setStyleSheet("QLabel { background: rgba(0, 0, 0, 0.06); border-radius: 6px; }")
        layout.addWidget(self.video_label, 1)

        controls = QHBoxLayout()
        self.play_btn = PushButton(FluentIcon.PLAY, self.tr("播放"))
        self.play_btn.clicked.connect(self.toggle_playback)
        controls.addWidget(self.play_btn)
        self.time_label = BodyLabel("00:00 / 00:00")
        controls.addWidget(self.time_label)
        layout.addLayout(controls)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderMoved.connect(lambda value: self.seek_to(value / 1000 * self.duration))
        layout.addWidget(self.slider)
        self.timeline = TimelineWidget()
        self.timeline.seek_requested.connect(self.seek_to)
        layout.addWidget(self.timeline)
        return panel

    def _build_detail_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(BodyLabel(self.tr("当前帧详情与标注草稿")))
        self.detail_label = BodyLabel(self.tr("未选择关键帧"))
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.detail_label)
        self.ocr_text = QPlainTextEdit()
        self.ocr_text.setReadOnly(True)
        self.ocr_text.setPlaceholderText(self.tr("OCR 文本会显示在这里"))
        layout.addWidget(self.ocr_text, 1)

        form = QGridLayout()
        form.addWidget(BodyLabel(self.tr("模板名")), 0, 0)
        self.template_name_edit = LineEdit()
        form.addWidget(self.template_name_edit, 0, 1)
        form.addWidget(BodyLabel(self.tr("备注")), 1, 0)
        self.notes_edit = LineEdit()
        form.addWidget(self.notes_edit, 1, 1)
        layout.addLayout(form)
        draft_row = QHBoxLayout()
        draft_btn = PushButton(FluentIcon.ADD_TO, self.tr("使用 OCR 框生成草稿"))
        draft_btn.clicked.connect(self.use_ocr_boxes_as_draft)
        draft_row.addWidget(draft_btn)
        remove_box_btn = PushButton(FluentIcon.REMOVE, self.tr("删除最后一个框"))
        remove_box_btn.clicked.connect(self.remove_last_annotation_box)
        draft_row.addWidget(remove_box_btn)
        layout.addLayout(draft_row)
        self.boxes_edit = QPlainTextEdit()
        self.boxes_edit.setPlaceholderText(self.tr("标注框 JSON，例如 [{\"label\":\"按钮\",\"bbox\":[x,y,w,h]}]"))
        self.boxes_edit.setMinimumHeight(110)
        self.boxes_edit.textChanged.connect(self.refresh_annotation_overlay)
        layout.addWidget(self.boxes_edit)

        buttons = QHBoxLayout()
        selected_btn = PushButton(FluentIcon.ADD, self.tr("挑选"))
        selected_btn.clicked.connect(lambda: self.update_current_frame_status(FRAME_STATUS_SELECTED))
        buttons.addWidget(selected_btn)
        confirm_btn = PrimaryPushButton(FluentIcon.SAVE, self.tr("确认"))
        confirm_btn.clicked.connect(self.confirm_current_frame)
        buttons.addWidget(confirm_btn)
        discard_btn = PushButton(FluentIcon.DELETE, self.tr("丢弃"))
        discard_btn.clicked.connect(lambda: self.update_current_frame_status(FRAME_STATUS_DISCARDED))
        buttons.addWidget(discard_btn)
        layout.addLayout(buttons)
        return panel

    def refresh_packages(self):
        query = self.search_box.text().strip().lower() if hasattr(self, "search_box") else ""
        packages = []
        for package in self.store.list_packages():
            summary = package.summary()
            text = " ".join(str(value) for value in summary.values()).lower()
            if not query or query in text:
                packages.append((package, summary))
        self.package_table.setRowCount(len(packages))
        for row, (package, summary) in enumerate(packages):
            values = [
                summary["created_at"],
                format_seconds(summary["duration_seconds"]),
                str(summary["event_count"]),
                summary["ocr_status"],
                summary["annotation_status"],
                summary["export_status"],
                summary["status"],
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(PACKAGE_ROLE, package.session_id)
                self.package_table.setItem(row, col, item)
        self.package_table.resizeColumnsToContents()

    def open_selected_package(self):
        row = self.package_table.currentRow()
        if row < 0:
            alert_error(self.tr("请先选择一个录屏包"))
            return
        item = self.package_table.item(row, 0)
        session_id = item.data(PACKAGE_ROLE)
        self.open_package(self.store.package(session_id))

    def open_package(self, package):
        self.current_package = package
        meta = package.load_meta()
        self.duration = float(meta.get("duration_seconds", 0) or 0)
        self.events = package.load_events()
        self.timeline.set_data(self.duration, self.events, 0)
        self.load_keyframes()
        self.open_video()
        self.seek_to(0)
        self.stack.setCurrentIndex(1)

    def back_to_list(self):
        self.stop_playback()
        if self.video is not None:
            self.video.release()
            self.video = None
        self.refresh_packages()
        self.stack.setCurrentIndex(0)

    def open_video(self):
        if self.video is not None:
            self.video.release()
        self.video = cv2.VideoCapture(self.current_package.recording_path)
        if self.video.isOpened():
            real_duration = self.video.get(cv2.CAP_PROP_FRAME_COUNT) / max(1, self.video.get(cv2.CAP_PROP_FPS))
            if real_duration > 0:
                self.duration = real_duration
                self.timeline.set_data(self.duration, self.events, 0)

    def seek_to(self, seconds):
        seconds = max(0, min(float(seconds or 0), self.duration))
        if self.video is None:
            return
        self.video.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
        ok, frame = self.video.read()
        if ok:
            self.show_video_frame(frame, seconds)

    def show_video_frame(self, frame, seconds):
        pixmap = frame_to_pixmap(frame)
        ocr_boxes = []
        if self.current_frame and abs(seconds - float(self.current_frame.get("time", 0) or 0)) < 0.25:
            ocr_boxes = self.current_frame.get("ocr_boxes") or []
        self.video_label.set_frame_pixmap(pixmap, ocr_boxes, self.current_annotation_boxes())
        self.slider.blockSignals(True)
        value = int(seconds / self.duration * 1000) if self.duration > 0 else 0
        self.slider.setValue(max(0, min(1000, value)))
        self.slider.blockSignals(False)
        self.timeline.set_current_time(seconds)
        self.time_label.setText(f"{format_seconds(seconds)} / {format_seconds(self.duration)}")

    def toggle_playback(self):
        if self.play_timer.isActive():
            self.stop_playback()
        else:
            self.play_btn.setText(self.tr("暂停"))
            self.play_timer.start(100)

    def stop_playback(self):
        self.play_timer.stop()
        self.play_btn.setText(self.tr("播放"))

    def advance_video(self):
        if self.video is None:
            self.stop_playback()
            return
        ok, frame = self.video.read()
        if not ok:
            self.stop_playback()
            return
        seconds = self.video.get(cv2.CAP_PROP_POS_MSEC) / 1000
        self.show_video_frame(frame, seconds)

    def load_keyframes(self):
        self.keyframe_list.clear()
        if not self.current_package:
            return
        for frame in self.current_package.load_ocr_frames():
            item = QListWidgetItem(f"{format_seconds(frame.get('time'))}  {frame.get('status')}")
            item.setData(FRAME_ROLE, frame.get("id"))
            image_path = os.path.join(self.current_package.folder, frame.get("image_file", ""))
            if os.path.exists(image_path):
                item.setIcon(QIcon(QPixmap(image_path).scaled(160, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
            item.setToolTip(self.frame_tooltip(frame))
            self.keyframe_list.addItem(item)

    def frame_tooltip(self, frame):
        return (
            f"{frame.get('kind')} {frame.get('source_stage')}\n"
            f"{format_seconds(frame.get('time'))}\n"
            f"{frame.get('status')}"
        )

    def on_keyframe_selected(self, current, previous):
        if current is None or not self.current_package:
            return
        frame_id = current.data(FRAME_ROLE)
        frame = self.find_frame(frame_id)
        if not frame:
            return
        self.current_frame = frame
        self.current_frame_item = current
        self.seek_to(float(frame.get("time", 0) or 0))
        text = frame.get("ocr_text") or ""
        context = frame.get("candidate_context") or {}
        self.detail_label.setText(
            f"{frame.get('id')}\n{frame.get('kind')} / {frame.get('source_stage')}\n{frame.get('status')}"
        )
        self.ocr_text.setPlainText(text or "\n".join(context.get("texts") or []))
        annotation = self.find_annotation(frame.get("id"))
        self.template_name_edit.setText((annotation or {}).get("template_name", ""))
        self.notes_edit.setText((annotation or {}).get("notes", ""))
        self.boxes_edit.setPlainText(json.dumps((annotation or {}).get("boxes", []), ensure_ascii=False, indent=2))

    def current_annotation_boxes(self):
        try:
            data = json.loads(self.boxes_edit.toPlainText().strip() or "[]")
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def refresh_annotation_overlay(self):
        if hasattr(self, "video_label"):
            self.video_label.set_annotation_boxes(self.current_annotation_boxes())

    def add_annotation_box(self, box):
        if not self.current_frame:
            return
        boxes = self.current_annotation_boxes()
        label = self.template_name_edit.text().strip()
        box["label"] = label
        boxes.append(box)
        self.boxes_edit.setPlainText(json.dumps(boxes, ensure_ascii=False, indent=2))

    def remove_last_annotation_box(self):
        boxes = self.current_annotation_boxes()
        if not boxes:
            return
        boxes.pop()
        self.boxes_edit.setPlainText(json.dumps(boxes, ensure_ascii=False, indent=2))

    def find_frame(self, frame_id):
        for frame in self.current_package.load_ocr_frames():
            if frame.get("id") == frame_id:
                return frame
        return None

    def find_annotation(self, frame_id):
        for annotation in self.current_package.load_annotations():
            if annotation.get("frame_id") == frame_id:
                return annotation
        return None

    def selected_frame_ids(self):
        return [
            item.data(FRAME_ROLE)
            for item in self.keyframe_list.selectedItems()
            if item.data(FRAME_ROLE)
        ]

    def bulk_update_selected_frames(self, status):
        if not self.current_package:
            return
        frame_ids = self.selected_frame_ids()
        if not frame_ids:
            alert_error(self.tr("请先选择关键帧"))
            return
        dialog = MessageBox(
            self.tr("批量操作"),
            self.tr("将影响 {count} 个关键帧，状态改为：{status}").format(count=len(frame_ids), status=status),
            self.window(),
        )
        if not dialog.exec():
            return
        frame_id_set = set(frame_ids)
        frames = self.current_package.load_ocr_frames()
        for frame in frames:
            if frame.get("id") in frame_id_set:
                frame["status"] = status
        annotations = self.current_package.load_annotations()
        annotation_by_frame = {item.get("frame_id"): item for item in annotations}
        for frame_id in frame_ids:
            annotation = annotation_by_frame.get(frame_id)
            if status == FRAME_STATUS_DISCARDED:
                if annotation:
                    annotation["status"] = FRAME_STATUS_DISCARDED
            elif annotation is None:
                annotations.append({
                    "frame_id": frame_id,
                    "status": ANNOTATION_STATUS_DRAFT,
                    "template_name": "",
                    "notes": "",
                    "boxes": [],
                })
        self.current_package.save_ocr_frames(frames)
        self.current_package.save_annotations(annotations)
        self.load_keyframes()
        alert_info(self.tr("批量操作完成: {count} 个关键帧").format(count=len(frame_ids)))

    def ocr_all_operation_frames(self):
        self.start_ocr_worker("all")

    def ocr_current_frame(self):
        seconds = self.slider.value() / 1000 * self.duration if self.duration > 0 else 0
        self.start_ocr_worker("current", seconds=seconds)

    def start_ocr_worker(self, mode, seconds=0):
        if not self.current_package:
            return
        self.set_busy(True, self.tr("准备 OCR..."))
        self.ocr_worker = OcrWorker(self.current_package, mode, seconds=seconds)
        self.ocr_worker.signals.progress.connect(self.on_worker_progress)
        self.ocr_worker.signals.finished.connect(self.on_worker_finished)
        self.ocr_worker.signals.failed.connect(self.on_worker_failed)
        QThreadPool.globalInstance().start(self.ocr_worker)

    def cancel_worker(self):
        if self.ocr_worker is not None:
            self.ocr_worker.cancel_requested = True

    def on_worker_progress(self, done, total, message):
        self.progress_label.setText(message)
        self.progress_bar.setMaximum(max(1, total))
        self.progress_bar.setValue(done)

    def on_worker_finished(self, frames):
        self.set_busy(False, "")
        self.load_keyframes()
        alert_info(self.tr("OCR 加工完成: {count} 帧").format(count=len(frames)))

    def on_worker_failed(self, message):
        self.set_busy(False, "")
        alert_error(self.tr("OCR 加工失败: {message}").format(message=message))

    def set_busy(self, busy, message):
        self.progress_label.setText(message)
        self.progress_bar.setVisible(busy)
        self.cancel_btn.setVisible(busy)
        for button in [self.ocr_all_btn, self.ocr_current_btn, self.export_btn]:
            button.setEnabled(not busy)

    def update_current_frame_status(self, status):
        if not self.current_frame or not self.current_package:
            return
        frame_id = self.current_frame.get("id")
        frames = self.current_package.load_ocr_frames()
        for frame in frames:
            if frame.get("id") == frame_id:
                frame["status"] = status
                self.current_frame = frame
                break
        annotations = self.current_package.load_annotations()
        annotation = None
        for item in annotations:
            if item.get("frame_id") == frame_id:
                annotation = item
                break
        if status == FRAME_STATUS_DISCARDED:
            if annotation:
                annotation["status"] = FRAME_STATUS_DISCARDED
        elif annotation is None:
            annotations.append({
                "frame_id": frame_id,
                "status": ANNOTATION_STATUS_DRAFT,
                "template_name": self.template_name_edit.text().strip(),
                "notes": self.notes_edit.text().strip(),
                "boxes": self.current_annotation_boxes(),
            })
        else:
            annotation.update({
                "status": ANNOTATION_STATUS_DRAFT,
                "template_name": self.template_name_edit.text().strip(),
                "notes": self.notes_edit.text().strip(),
                "boxes": self.current_annotation_boxes(),
            })
        self.current_package.save_ocr_frames(frames)
        self.current_package.save_annotations(annotations)
        self.load_keyframes()
        alert_info(self.tr("关键帧状态已更新: {status}").format(status=status))

    def use_ocr_boxes_as_draft(self):
        if not self.current_frame:
            return
        boxes = []
        fallback_label = self.template_name_edit.text().strip()
        for item in self.current_frame.get("ocr_boxes") or []:
            bbox = item.get("bbox") or []
            if len(bbox) != 4:
                continue
            boxes.append({
                "label": fallback_label or item.get("text") or "",
                "bbox": [int(v) for v in bbox],
                "source_text": item.get("text", ""),
                "confidence": item.get("confidence", 0),
            })
        self.boxes_edit.setPlainText(json.dumps(boxes, ensure_ascii=False, indent=2))
        self.seek_to(float(self.current_frame.get("time", 0) or 0))

    def confirm_current_frame(self):
        if not self.current_frame or not self.current_package:
            return
        frame_id = self.current_frame.get("id")
        frames = self.current_package.load_ocr_frames()
        for frame in frames:
            if frame.get("id") == frame_id:
                frame["status"] = "已确认"
                self.current_frame = frame
                break
        annotations = self.current_package.load_annotations()
        annotation = None
        for item in annotations:
            if item.get("frame_id") == frame_id:
                annotation = item
                break
        if annotation is None:
            annotation = {"frame_id": frame_id, "boxes": []}
            annotations.append(annotation)
        try:
            boxes = json.loads(self.boxes_edit.toPlainText().strip() or "[]")
            if not isinstance(boxes, list):
                raise ValueError("boxes must be a JSON list")
        except Exception as e:
            alert_error(self.tr("标注框 JSON 无效: {e}").format(e=e))
            return
        annotation.update({
            "status": ANNOTATION_STATUS_CONFIRMED,
            "template_name": self.template_name_edit.text().strip(),
            "notes": self.notes_edit.text().strip(),
            "boxes": boxes,
        })
        self.current_package.save_ocr_frames(frames)
        self.current_package.save_annotations(annotations)
        self.load_keyframes()
        alert_info(self.tr("关键帧已确认"))

    def export_confirmed(self):
        if not self.current_package:
            return
        try:
            manifest = self.current_package.export_confirmed()
            alert_info(self.tr("导出完成: {count} 帧").format(count=len(manifest.get("frames", []))))
            self.refresh_packages()
        except Exception as e:
            alert_error(self.tr("导出失败: {e}").format(e=e))


class VideoTemplateTab(QWidget):
    def __init__(self, config=None):
        super().__init__()
        self.setObjectName("VideoTemplateTab")
        self.store = VideoTemplateStore()
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.tabs = QTabWidget()
        self.record_page = RecordVideoTemplatePage(self.store)
        self.edit_page = EditVideoTemplatePage(self.store)
        self.record_page.package_created.connect(self.edit_page.refresh_packages)
        self.tabs.addTab(self.record_page, self.tr("录屏"))
        self.tabs.addTab(self.edit_page, self.tr("编辑录屏模板"))
        layout.addWidget(self.tabs, 1)
