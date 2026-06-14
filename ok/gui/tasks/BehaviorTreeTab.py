import copy
import json
import os
import uuid

from PySide6.QtCore import QPoint, QTimer, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QSpinBox,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidgetAction,
    QWidget,
)
from qfluentwidgets import BodyLabel, FluentIcon, MessageBox, PrimaryPushButton, PushButton

from ok import og
from ok.gui.Communicate import communicate
from ok.gui.common.OKIcon import OKIcon
from ok.gui.widget.Tab import Tab
from ok.task.behavior_tree import (
    BehaviorTreeParamSpec,
    behavior_tree_node_type_spec,
    behavior_tree_node_type_specs,
    behavior_tree_node_param_specs,
    create_default_behavior_tree,
    ensure_tree_uid,
    validate_behavior_tree,
)
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)


NODE_WIDTH = 190
NODE_HEIGHT = 68
NODE_X_GAP = 42
NODE_Y_GAP = 110


def make_combo_searchable(combo: QComboBox):
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.NoInsert)
    combo.completer().setCompletionMode(QCompleter.PopupCompletion)
    combo.completer().setFilterMode(Qt.MatchContains)
    combo.completer().setCaseSensitivity(Qt.CaseInsensitive)


def combo_current_data(combo: QComboBox, default=""):
    text = combo.currentText()
    for index in range(combo.count()):
        if combo.itemData(index) == text:
            return combo.itemData(index)
        if combo.itemText(index) == text:
            data = combo.itemData(index)
            return data if data not in (None, "") else text
    data = combo.currentData()
    if data not in (None, ""):
        return data
    return default or text


class BehaviorTreeNodeItem(QGraphicsRectItem):
    def __init__(self, tab, node, x, y):
        super().__init__(0, 0, NODE_WIDTH, NODE_HEIGHT)
        self.tab = tab
        self.node = node
        self.uid = node.get("uid")
        self.status = ""
        self.setPos(x, y)
        self.setAcceptHoverEvents(True)
        self.setPen(QPen(QColor("#5f6b7a"), 1.5))
        self.setBrush(QBrush(QColor("#262b31")))
        self.type_strip = QGraphicsRectItem(0, 0, 7, NODE_HEIGHT, self)
        self.type_strip.setPen(QPen(Qt.NoPen))
        self.type_strip.setBrush(QBrush(self.type_color(node.get("type", ""))))

        title = node.get("name") or self.uid or ""
        if len(title) > 24:
            title = title[:21] + "..."
        self.title_item = QGraphicsTextItem(title, self)
        self.title_item.setDefaultTextColor(QColor("#f2f4f8"))
        self.title_item.setTextWidth(NODE_WIDTH - 18)
        self.title_item.setPos(9, 7)

        node_type = node.get("type", "")
        params = node.get("params") or {}
        detail = node_type
        if params.get("action"):
            detail = f"{node_type}: {params.get('action')}"
        elif params.get("condition"):
            detail = f"{node_type}: {params.get('condition')}"
        self.detail_item = QGraphicsTextItem(detail, self)
        self.detail_item.setDefaultTextColor(QColor("#aeb7c2"))
        self.detail_item.setTextWidth(NODE_WIDTH - 18)
        self.detail_item.setPos(9, 34)

        self.status_item = QGraphicsTextItem("", self)
        self.status_item.setDefaultTextColor(QColor("#ffffff"))
        self.status_item.setPos(NODE_WIDTH - 62, NODE_HEIGHT - 24)
        self.status_dot = QGraphicsRectItem(NODE_WIDTH - 20, 10, 10, 10, self)
        self.status_dot.setPen(QPen(Qt.NoPen))
        self.status_dot.setBrush(QBrush(QColor("#5f6b7a")))

    def set_selected(self, selected):
        color = QColor("#4aa3ff") if selected else self.status_color(self.status)
        width = 3 if selected else 1.5
        self.setPen(QPen(color, width))

    def set_status(self, status):
        self.status = status or ""
        self.setBrush(QBrush(self.fill_color(self.status)))
        self.setPen(QPen(self.status_color(self.status), 2 if status else 1.5))
        self.status_item.setPlainText(status or "")
        self.status_dot.setBrush(QBrush(self.status_color(self.status)))

    @staticmethod
    def fill_color(status):
        return {
            "running": QColor("#5a4b16"),
            "success": QColor("#143d2a"),
            "failure": QColor("#4a1f24"),
            "error": QColor("#5a1820"),
            "skipped": QColor("#33363a"),
        }.get(status, QColor("#262b31"))

    @staticmethod
    def status_color(status):
        return {
            "running": QColor("#f2c94c"),
            "success": QColor("#27ae60"),
            "failure": QColor("#eb5757"),
            "error": QColor("#eb5757"),
            "skipped": QColor("#8a8a8a"),
        }.get(status, QColor("#5f6b7a"))

    @staticmethod
    def type_color(node_type):
        return {
            "selector": QColor("#6c8cff"),
            "sequence": QColor("#37b24d"),
            "condition": QColor("#f2c94c"),
            "action": QColor("#56ccf2"),
            "repeat_until": QColor("#bb6bd9"),
            "retry": QColor("#f2994a"),
            "timeout": QColor("#eb5757"),
            "wait": QColor("#8a8a8a"),
            "screenshot": QColor("#2f80ed"),
        }.get(node_type, QColor("#5f6b7a"))


class BehaviorTreeGraphView(QGraphicsView):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setInteractive(True)
        self.setMinimumWidth(560)
        self.zoom = 1.0
        self.node_items = {}
        self.edge_items = []
        self.layout_widths = {}
        self.pan_start_pos = None
        self.pan_start_h = 0
        self.pan_start_v = 0
        self.pan_pressed_uid = None
        self.pan_moved = False

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        painter.fillRect(rect, QColor("#1f2328"))
        grid = 28
        left = int(rect.left()) - (int(rect.left()) % grid)
        top = int(rect.top()) - (int(rect.top()) % grid)
        pen = QPen(QColor("#2b3138"), 1)
        painter.setPen(pen)
        x = left
        while x < rect.right():
            painter.drawLine(x, rect.top(), x, rect.bottom())
            x += grid
        y = top
        while y < rect.bottom():
            painter.drawLine(rect.left(), y, rect.right(), y)
            y += grid

    def rebuild(self, root):
        self.scene.clear()
        self.node_items = {}
        self.edge_items = []
        self.layout_widths = {}
        if not root:
            self.setSceneRect(0, 0, 1, 1)
            return
        self._measure(root)
        total_width = max(self.layout_widths.get(root.get("uid"), NODE_WIDTH), NODE_WIDTH)
        self._place(root, 20, 20, total_width)
        self.setSceneRect(self.scene.itemsBoundingRect().adjusted(-30, -30, 30, 30))
        self.fit_to_content()

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        new_zoom = self.zoom * factor
        if 0.35 <= new_zoom <= 2.5:
            self.zoom = new_zoom
            self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pan_start_pos = event.position().toPoint()
            self.pan_start_h = self.horizontalScrollBar().value()
            self.pan_start_v = self.verticalScrollBar().value()
            self.pan_pressed_uid = self.node_uid_at(event.position().toPoint())
            self.pan_moved = False
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.pan_start_pos is not None and event.buttons() & Qt.LeftButton:
            pos = event.position().toPoint()
            delta = pos - self.pan_start_pos
            if abs(delta.x()) > 3 or abs(delta.y()) > 3:
                self.pan_moved = True
            self.horizontalScrollBar().setValue(self.pan_start_h - delta.x())
            self.verticalScrollBar().setValue(self.pan_start_v - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pan_start_pos is not None:
            uid = self.pan_pressed_uid
            moved = self.pan_moved
            self.pan_start_pos = None
            self.pan_pressed_uid = None
            self.pan_moved = False
            self.unsetCursor()
            if uid and not moved:
                self.tab.select_node(uid)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def node_uid_at(self, viewport_pos):
        item = self.itemAt(viewport_pos)
        while item is not None:
            if isinstance(item, BehaviorTreeNodeItem):
                return item.uid
            item = item.parentItem()
        return None

    def fit_to_content(self):
        rect = self.scene.itemsBoundingRect()
        if rect.isNull():
            return
        self.resetTransform()
        self.zoom = 1.0
        self.fitInView(QRectF(rect).adjusted(-40, -40, 40, 40), Qt.KeepAspectRatio)

    def _measure(self, node):
        children = node.get("children") or []
        if not children:
            self.layout_widths[node.get("uid")] = NODE_WIDTH
            return NODE_WIDTH
        width = sum(self._measure(child) for child in children) + NODE_X_GAP * (len(children) - 1)
        self.layout_widths[node.get("uid")] = max(width, NODE_WIDTH)
        return self.layout_widths[node.get("uid")]

    def _place(self, node, x, y, width):
        node_x = x + (width - NODE_WIDTH) / 2
        item = BehaviorTreeNodeItem(self.tab, node, node_x, y)
        self.scene.addItem(item)
        self.node_items[node.get("uid")] = item

        child_x = x
        for child in node.get("children") or []:
            child_width = self.layout_widths.get(child.get("uid"), NODE_WIDTH)
            child_item = self._place(child, child_x, y + NODE_Y_GAP, child_width)
            self._add_edge(item, child_item)
            child_x += child_width + NODE_X_GAP
        return item

    def _add_edge(self, parent_item, child_item):
        from PySide6.QtGui import QPainterPath
        start = parent_item.scenePos() + parent_item.rect().center()
        start.setY(start.y() + NODE_HEIGHT / 2)
        end = child_item.scenePos() + child_item.rect().center()
        end.setY(end.y() - NODE_HEIGHT / 2)
        mid_y = (start.y() + end.y()) / 2
        path = QPainterPath(start)
        path.cubicTo(start.x(), mid_y, end.x(), mid_y, end.x(), end.y())
        edge = QGraphicsPathItem(path)
        edge.setPen(QPen(QColor("#59636e"), 2))
        edge.setZValue(-1)
        self.scene.addItem(edge)
        self.edge_items.append(edge)

    def select_uid(self, uid):
        for node_uid, item in self.node_items.items():
            item.set_selected(node_uid == uid)
        if uid in self.node_items:
            self.centerOn(self.node_items[uid])

    def set_node_status(self, uid, status):
        item = self.node_items.get(uid)
        if item:
            item.set_status(status)

    def clear_statuses(self):
        for item in self.node_items.values():
            item.set_status("")


class TemplateListEditor(QWidget):
    def __init__(self, choices, values, changed_callback, add_text, remove_text):
        super().__init__()
        self.choices = list(choices or [])
        self.changed_callback = changed_callback
        self.remove_text = remove_text
        self.rows = []
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.layout.addLayout(self.rows_layout)
        self.add_button = PushButton(FluentIcon.ADD, add_text)
        self.add_button.clicked.connect(lambda: self.add_row(""))
        self.layout.addWidget(self.add_button)
        values = values if isinstance(values, list) else []
        for value in values:
            self.add_row(value, emit=False)
        if not self.rows:
            self.add_row("", emit=False)

    def add_row(self, value="", emit=True):
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        combo = QComboBox()
        make_combo_searchable(combo)
        combo.addItems(self.choices)
        if value and combo.findText(str(value)) < 0:
            combo.addItem(str(value))
        index = combo.findText(str(value)) if value else -1
        if index >= 0:
            combo.setCurrentIndex(index)
        remove_button = PushButton(FluentIcon.REMOVE, self.remove_text)
        remove_button.clicked.connect(lambda: self.remove_row(row))
        combo.currentTextChanged.connect(self.changed_callback)
        row_layout.addWidget(combo, 1)
        row_layout.addWidget(remove_button)
        self.rows_layout.addWidget(row)
        self.rows.append((row, combo))
        if emit:
            self.changed_callback()

    def remove_row(self, row):
        if len(self.rows) <= 1:
            self.rows[0][1].setCurrentText("")
            self.changed_callback()
            return
        self.rows = [(row_widget, combo) for row_widget, combo in self.rows if row_widget is not row]
        self.rows_layout.removeWidget(row)
        row.deleteLater()
        self.changed_callback()

    def values(self):
        return [combo.currentText() for _, combo in self.rows if combo.currentText()]


class NodeTypeDropdown(QWidget):
    currentNodeTypeChanged = Signal(str)

    def __init__(self, translate, parent=None):
        super().__init__(parent)
        self.translate = translate
        self.specs = behavior_tree_node_type_specs()
        self.current_type = self.specs[0].node_type if self.specs else ""
        self.button = QToolButton()
        self.button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.button.setPopupMode(QToolButton.MenuButtonPopup)
        self.button.setArrowType(Qt.DownArrow)
        self.button.setMinimumHeight(32)
        self.button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.button.clicked.connect(self.show_menu)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.button, 1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.set_current_node_type(self.current_type, emit=False)

    def current_node_type(self):
        return self.current_type

    def set_current_node_type(self, node_type, emit=False):
        if not node_type:
            return
        old_type = self.current_type
        self.current_type = node_type
        spec = self.spec_by_type(node_type)
        if spec:
            self.button.setText(f"{self.translate(spec.category)} / {self.translate(spec.label)}")
        else:
            self.button.setText(node_type)
        if emit and old_type != node_type:
            self.currentNodeTypeChanged.emit(node_type)

    def is_searchable(self):
        return True

    def spec_by_type(self, node_type):
        return next((spec for spec in self.specs if spec.node_type == node_type), None)

    def show_menu(self):
        menu = QMenu(self)
        search = QLineEdit(menu)
        search.setPlaceholderText(self.translate("Search"))
        search_action = QWidgetAction(menu)
        search_action.setDefaultWidget(search)
        menu.addAction(search_action)
        menu.addSeparator()

        category_records = []
        categories = {}
        for spec in self.specs:
            categories.setdefault(spec.category, []).append(spec)
        for category, specs in categories.items():
            sub_menu = menu.addMenu(self.translate(category))
            child_actions = []
            for spec in specs:
                action = sub_menu.addAction(self.translate(spec.label))
                action.setData(spec.node_type)
                action.triggered.connect(lambda checked=False, value=spec.node_type: self.set_current_node_type(value, emit=True))
                child_actions.append(action)
            category_records.append((sub_menu.menuAction(), child_actions))

        def apply_filter(text):
            lowered = text.strip().lower()
            for category_action, child_actions in category_records:
                any_visible = False
                for action in child_actions:
                    haystack = f"{action.text()} {action.data()}".lower()
                    visible = not lowered or lowered in haystack
                    action.setVisible(visible)
                    any_visible = any_visible or visible
                category_action.setVisible(any_visible)

        search.textChanged.connect(apply_filter)
        QTimer.singleShot(0, search.setFocus)
        menu.exec(self.button.mapToGlobal(QPoint(0, self.button.height())))


class BehaviorTreeTab(Tab):
    def __init__(self):
        super().__init__()
        self.tree_data = None
        self.current_path = None
        self.node_by_uid = {}
        self.item_by_uid = {}
        self.updating_selection = False
        self.updating_node_form = False
        self.param_widgets = {}

        self.toolbar = QHBoxLayout()
        self.new_button = PushButton(FluentIcon.ADD, self.tr("New"))
        self.copy_button = PushButton(FluentIcon.COPY, self.tr("Copy"))
        self.delete_button = PushButton(FluentIcon.DELETE, self.tr("Delete"))
        self.save_button = PrimaryPushButton(FluentIcon.SAVE, self.tr("Save"))
        self.refresh_button = PushButton(FluentIcon.SYNC, self.tr("Refresh Tasks"))
        self.run_button = PushButton(FluentIcon.PLAY, self.tr("Run Selected Task"))
        self.stop_button = PushButton(OKIcon.STOP, self.tr("Stop Task"))
        self.stop_button.setEnabled(False)
        for button in [
            self.new_button,
            self.copy_button,
            self.delete_button,
            self.save_button,
            self.refresh_button,
            self.run_button,
            self.stop_button,
        ]:
            self.toolbar.addWidget(button)
        self.toolbar.addStretch(1)
        self.addLayout(self.toolbar)

        self.error_label = BodyLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.add_widget(self.error_label)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.file_list = QListWidget()
        self.tree_widget = QTreeWidget()
        self.tree_widget.setHeaderLabels([self.tr("Node"), self.tr("Type"), self.tr("Status")])
        self.tree_widget.hide()
        self.graph_view = BehaviorTreeGraphView(self)
        self.property_scroll = QScrollArea()
        self.property_scroll.setWidgetResizable(True)
        self.property_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.property_scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.property_panel = QWidget()
        self.property_layout = QVBoxLayout(self.property_panel)
        self.property_layout.setContentsMargins(8, 0, 0, 0)
        self.property_layout.setSpacing(8)

        self.name_edit = QLineEdit()
        self.description_edit = QLineEdit()
        self.selected_node_name_edit = QLineEdit()
        self.selected_node_type_combo = NodeTypeDropdown(self.tr)
        self.selected_node_enabled_check = QCheckBox()
        self.selected_node_comment_edit = QPlainTextEdit()
        self.selected_node_comment_edit.setMaximumHeight(62)
        self.node_json_edit = QPlainTextEdit()
        self.node_json_edit.setMinimumHeight(180)
        self.node_json_edit.setPlaceholderText(self.tr("Select a node to edit its JSON."))
        self.node_form = QWidget()
        self.node_form_layout = QFormLayout(self.node_form)
        self.node_form_layout.setContentsMargins(0, 0, 0, 0)
        self.node_form_layout.setSpacing(8)
        self.param_form = QWidget()
        self.param_form_layout = QFormLayout(self.param_form)
        self.param_form_layout.setContentsMargins(0, 0, 0, 0)
        self.param_form_layout.setSpacing(8)
        self.last_screenshot_label = BodyLabel("")
        self.screenshot_preview = QLabel()
        self.screenshot_preview.setMinimumHeight(120)
        self.screenshot_preview.setAlignment(Qt.AlignCenter)
        self.node_type_combo = NodeTypeDropdown(self.tr)
        self.node_buttons = QHBoxLayout()
        self.add_child_button = PushButton(FluentIcon.ADD, self.tr("Add Child"))
        self.copy_node_button = PushButton(FluentIcon.COPY, self.tr("Copy Node"))
        self.remove_node_button = PushButton(FluentIcon.REMOVE, self.tr("Remove Node"))
        self.move_up_button = PushButton(FluentIcon.UP, self.tr("Move Up"))
        self.move_down_button = PushButton(FluentIcon.DOWN, self.tr("Move Down"))
        for button in [
            self.add_child_button,
            self.copy_node_button,
            self.remove_node_button,
            self.move_up_button,
            self.move_down_button,
        ]:
            self.node_buttons.addWidget(button)
        self.node_buttons.addStretch(1)
        self.template_combo = QComboBox()
        make_combo_searchable(self.template_combo)
        self.insert_template_button = PushButton(FluentIcon.ADD_TO, self.tr("Insert Template"))

        self.property_layout.addWidget(QLabel(self.tr("Task Name")))
        self.property_layout.addWidget(self.name_edit)
        self.property_layout.addWidget(QLabel(self.tr("Task Description")))
        self.property_layout.addWidget(self.description_edit)
        self.property_layout.addWidget(QLabel(self.tr("New Node Type")))
        self.property_layout.addWidget(self.node_type_combo)
        self.property_layout.addLayout(self.node_buttons)
        self.property_layout.addWidget(QLabel(self.tr("Template")))
        self.property_layout.addWidget(self.template_combo)
        self.property_layout.addWidget(self.insert_template_button)
        self.property_layout.addWidget(QLabel(self.tr("Selected Node")))
        self.node_form_layout.addRow(self.tr("Node Name"), self.selected_node_name_edit)
        self.node_form_layout.addRow(self.tr("Node Type"), self.selected_node_type_combo)
        self.node_form_layout.addRow(self.tr("Enabled"), self.selected_node_enabled_check)
        self.node_form_layout.addRow(self.tr("Comment"), self.selected_node_comment_edit)
        self.property_layout.addWidget(self.node_form)
        self.property_layout.addWidget(QLabel(self.tr("Parameters")))
        self.property_layout.addWidget(self.param_form)
        self.property_layout.addWidget(QLabel(self.tr("Advanced JSON")))
        self.property_layout.addWidget(self.node_json_edit)
        self.property_layout.addWidget(QLabel(self.tr("Last Screenshot")))
        self.property_layout.addWidget(self.last_screenshot_label)
        self.property_layout.addWidget(self.screenshot_preview)
        self.property_layout.addStretch(1)
        self.property_scroll.setWidget(self.property_panel)

        self.splitter.addWidget(self.file_list)
        self.splitter.addWidget(self.graph_view)
        self.splitter.addWidget(self.property_scroll)
        self.splitter.setSizes([220, 680, 520])
        self.add_widget(self.splitter, 1)

        self.new_button.clicked.connect(self.create_tree)
        self.copy_button.clicked.connect(self.copy_tree)
        self.delete_button.clicked.connect(self.delete_tree)
        self.save_button.clicked.connect(self.save_tree)
        self.refresh_button.clicked.connect(self.refresh_tasks)
        self.run_button.clicked.connect(self.run_selected_tree)
        self.stop_button.clicked.connect(self.stop_running_tree)
        self.add_child_button.clicked.connect(self.add_child_node)
        self.copy_node_button.clicked.connect(self.copy_selected_node)
        self.remove_node_button.clicked.connect(self.remove_selected_node)
        self.move_up_button.clicked.connect(lambda: self.move_selected_node(-1))
        self.move_down_button.clicked.connect(lambda: self.move_selected_node(1))
        self.insert_template_button.clicked.connect(self.insert_template)
        self.file_list.currentItemChanged.connect(self.load_selected_file)
        self.tree_widget.currentItemChanged.connect(self.load_selected_node)
        self.name_edit.textChanged.connect(self.update_tree_header)
        self.description_edit.textChanged.connect(self.update_tree_header)
        self.selected_node_name_edit.textChanged.connect(self.update_selected_node_from_form)
        self.selected_node_type_combo.currentNodeTypeChanged.connect(self.on_selected_node_type_changed)
        self.selected_node_enabled_check.toggled.connect(self.update_selected_node_from_form)
        self.selected_node_comment_edit.textChanged.connect(self.update_selected_node_from_form)

        communicate.behavior_tree_node_status.connect(self.on_node_status)
        communicate.behavior_tree_screenshot.connect(self.on_screenshot)
        communicate.task.connect(self.on_task_changed)
        communicate.task_done.connect(self.on_task_changed)
        communicate.task_list_updated.connect(self.reload_file_list)

        self.reload_file_list()
        self.reload_templates()

    def tree_folder(self):
        return og.task_manager.behavior_tree_loader.tree_folder

    def set_node_type_combo_value(self, combo, node_type):
        combo.set_current_node_type(node_type)

    def reload_file_list(self):
        self.update_error_label()
        selected = self.current_path
        self.file_list.blockSignals(True)
        self.file_list.clear()
        os.makedirs(self.tree_folder(), exist_ok=True)
        paths = [
            os.path.join(self.tree_folder(), name)
            for name in sorted(os.listdir(self.tree_folder()))
            if name.lower().endswith(".json")
        ]
        for path in paths:
            item = QListWidgetItem(os.path.basename(path))
            item.setData(Qt.UserRole, path)
            self.file_list.addItem(item)
            if selected and os.path.normpath(path) == os.path.normpath(selected):
                self.file_list.setCurrentItem(item)
        self.file_list.blockSignals(False)
        if self.file_list.currentItem() is None and self.file_list.count() > 0:
            self.file_list.setCurrentRow(0)
        elif self.file_list.count() == 0:
            self.set_tree_data(None, None)
        elif self.file_list.currentItem() is not None:
            self.load_selected_file(self.file_list.currentItem())

    def reload_templates(self):
        self.template_combo.clear()
        try:
            from ok.gui.tasks.TemplateTab import load_coco
            names = set()
            feature_set = getattr(og.executor, "feature_set", None)
            if feature_set is not None:
                names.update(getattr(feature_set, "feature_dict", {}).keys())
            coco = load_coco()
            names.update({
                category.get("name")
                for category in coco.get("categories", [])
                if category.get("name")
            })
            self.template_combo.addItems(sorted(names))
        except Exception as e:
            logger.error(f"Failed to load behavior tree template list: {e}")

    def load_selected_file(self, current, previous=None):
        if current is None:
            return
        try:
            self.apply_node_json()
        except Exception as e:
            self.notify_error(str(e))
            if previous is not None:
                self.file_list.blockSignals(True)
                self.file_list.setCurrentItem(previous)
                self.file_list.blockSignals(False)
            return
        path = current.data(Qt.UserRole)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            ensure_tree_uid(data)
            self.set_tree_data(path, data)
        except Exception as e:
            logger.error(f"Failed to load behavior tree file {path}: {e}")
            self.notify_error(str(e))

    def set_tree_data(self, path, data):
        self.current_path = path
        self.tree_data = data
        self.node_by_uid = {}
        self.item_by_uid = {}
        self.name_edit.blockSignals(True)
        self.description_edit.blockSignals(True)
        self.name_edit.setText(data.get("name", "") if data else "")
        self.description_edit.setText(data.get("description", "") if data else "")
        self.name_edit.blockSignals(False)
        self.description_edit.blockSignals(False)
        self.rebuild_tree_widget()
        self.update_run_buttons()

    def rebuild_tree_widget(self):
        self.tree_widget.clear()
        self.node_by_uid = {}
        self.item_by_uid = {}
        self.node_json_edit.clear()
        self.clear_node_form()
        self.graph_view.rebuild(None)
        if not self.tree_data:
            return
        root = self.tree_data.get("root")
        if isinstance(root, dict):
            self.tree_widget.addTopLevelItem(self.create_node_item(root))
            self.tree_widget.expandAll()
            self.graph_view.rebuild(root)
            self.clear_node_statuses()

    def create_node_item(self, node):
        uid = node.get("uid")
        self.node_by_uid[uid] = node
        item = QTreeWidgetItem([node.get("name", uid), node.get("type", ""), ""])
        item.setData(0, Qt.UserRole, uid)
        self.item_by_uid[uid] = item
        for child in node.get("children") or []:
            item.addChild(self.create_node_item(child))
        return item

    def load_selected_node(self, current, previous=None):
        if self.updating_selection or current is None:
            return
        if previous is not None:
            try:
                self.apply_node_json(previous)
            except Exception as e:
                self.notify_error(str(e))
                self.updating_selection = True
                self.tree_widget.setCurrentItem(previous)
                self.updating_selection = False
                return
        uid = current.data(0, Qt.UserRole)
        self.graph_view.select_uid(uid)
        node = self.node_by_uid.get(uid)
        if node:
            self.update_node_json_from_node(node)
            self.load_node_form(node)
            self.scroll_property_to_top()

    def update_tree_header(self):
        if self.is_current_tree_busy():
            return
        if not self.tree_data:
            return
        self.tree_data["name"] = self.name_edit.text()
        self.tree_data["description"] = self.description_edit.text()

    def current_node(self):
        item = self.tree_widget.currentItem()
        if not item:
            return None
        return self.node_by_uid.get(item.data(0, Qt.UserRole))

    def clear_node_form(self):
        self.updating_node_form = True
        self.selected_node_name_edit.clear()
        self.selected_node_type_combo.set_current_node_type("sequence")
        self.selected_node_enabled_check.setChecked(False)
        self.selected_node_comment_edit.clear()
        self.clear_param_form()
        self.updating_node_form = False

    def load_node_form(self, node):
        self.updating_node_form = True
        self.selected_node_name_edit.setText(node.get("name", ""))
        node_type = node.get("type", "sequence")
        self.set_node_type_combo_value(self.selected_node_type_combo, node_type)
        self.selected_node_enabled_check.setChecked(bool(node.get("enabled", True)))
        self.selected_node_comment_edit.setPlainText(node.get("comment", ""))
        self.updating_node_form = False
        self.rebuild_param_form(node)
        self.scroll_property_to_top()

    def rebuild_param_form(self, node):
        self.clear_param_form()
        specs = behavior_tree_node_param_specs(node, og.task_manager.behavior_tree_loader.registry)
        params = node.setdefault("params", {})
        for spec in specs:
            widget = self.create_param_widget(spec, params.get(spec.name, spec.default))
            self.param_widgets[spec.name] = (spec, widget)
            self.param_form_layout.addRow(self.tr(spec.label or spec.name), widget)

    def clear_param_form(self):
        self.param_widgets = {}
        while self.param_form_layout.rowCount():
            self.param_form_layout.removeRow(0)

    def create_param_widget(self, spec: BehaviorTreeParamSpec, value):
        value_type = spec.value_type
        if value_type == "bool":
            widget = QCheckBox()
            widget.setChecked(bool(value))
            widget.toggled.connect(self.update_selected_node_from_form)
            return widget
        if value_type == "int":
            widget = QSpinBox()
            widget.setRange(-999999, 999999)
            widget.setValue(int(value or 0))
            widget.valueChanged.connect(self.update_selected_node_from_form)
            return widget
        if value_type == "float":
            widget = QDoubleSpinBox()
            widget.setRange(-999999, 999999)
            widget.setDecimals(4)
            widget.setSingleStep(0.1)
            widget.setValue(float(value or 0))
            widget.valueChanged.connect(self.update_selected_node_from_form)
            return widget
        if value_type in {"choice", "template", "screen"}:
            widget = QComboBox()
            widget.setProperty("behavior_tree_param_name", spec.name)
            make_combo_searchable(widget)
            for item in self.param_choices(spec):
                widget.addItem(str(item))
            if value not in (None, "") and widget.findText(str(value)) < 0:
                widget.addItem(str(value))
            index = widget.findText(str(value)) if value not in (None, "") else -1
            if index >= 0:
                widget.setCurrentIndex(index)
            widget.currentTextChanged.connect(self.on_param_choice_changed)
            return widget
        if value_type == "template_list":
            widget = TemplateListEditor(
                self.param_choices(BehaviorTreeParamSpec(spec.name, "template")),
                value,
                self.update_selected_node_from_form,
                self.tr("Add Template"),
                self.tr("Remove"),
            )
            return widget
        if value_type == "json":
            widget = QPlainTextEdit()
            widget.setMaximumHeight(72)
            widget.setPlainText("" if value is None else json.dumps(value, ensure_ascii=False))
            widget.textChanged.connect(self.update_selected_node_from_form)
            return widget
        widget = QLineEdit()
        widget.setText("" if value is None else str(value))
        widget.textChanged.connect(self.update_selected_node_from_form)
        return widget

    def param_choices(self, spec):
        if spec.value_type == "template":
            return [self.template_combo.itemText(index) for index in range(self.template_combo.count())]
        if spec.value_type == "screen":
            screens = self.tree_data.get("screens") or {} if self.tree_data else {}
            return sorted(screens.keys())
        if callable(spec.choices):
            return spec.choices()
        return list(spec.choices or [])

    def read_param_widget(self, spec, widget):
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QSpinBox):
            return widget.value()
        if isinstance(widget, QDoubleSpinBox):
            return widget.value()
        if isinstance(widget, QComboBox):
            return widget.currentText()
        if isinstance(widget, QPlainTextEdit):
            text = widget.toPlainText().strip()
            if not text:
                return None
            return json.loads(text)
        if isinstance(widget, TemplateListEditor):
            return widget.values()
        return widget.text()

    def update_selected_node_from_form(self):
        if self.updating_node_form or self.is_current_tree_busy():
            return
        node = self.current_node()
        if not node:
            return
        node["name"] = self.selected_node_name_edit.text()
        node["type"] = self.selected_node_type_combo.current_node_type()
        if self.selected_node_enabled_check.isChecked():
            node.pop("enabled", None)
        else:
            node["enabled"] = False
        node["comment"] = self.selected_node_comment_edit.toPlainText()
        params = node.setdefault("params", {})
        for name, (spec, widget) in self.param_widgets.items():
            try:
                value = self.read_param_widget(spec, widget)
            except Exception as e:
                self.notify_error(f"{name}: {e}")
                continue
            if value in (None, "") and not spec.required:
                params.pop(name, None)
            else:
                params[name] = value
        self.refresh_selected_node_after_form_change(node)

    def on_selected_node_type_changed(self, node_type):
        if self.updating_node_form or self.is_current_tree_busy():
            return
        node = self.current_node()
        if not node:
            return
        node["type"] = node_type
        if node_type in {"selector", "sequence", "repeat_until", "retry", "timeout"}:
            node.setdefault("children", [])
        else:
            node.pop("children", None)
        node.setdefault("params", {})
        self.updating_node_form = True
        self.rebuild_param_form(node)
        self.updating_node_form = False
        self.update_selected_node_from_form()

    def on_param_choice_changed(self):
        if self.updating_node_form or self.is_current_tree_busy():
            return
        node = self.current_node()
        if not node:
            return
        sender = self.sender()
        param_name = sender.property("behavior_tree_param_name") if sender else ""
        self.update_selected_node_from_form()
        if node.get("type") in {"action", "condition"} and param_name in {"action", "condition"}:
            uid = node.get("uid")
            QTimer.singleShot(0, lambda: self.rebuild_param_form_for_node(uid))

    def rebuild_param_form_for_node(self, uid):
        node = self.current_node()
        if not node or node.get("uid") != uid:
            return
        self.updating_node_form = True
        self.rebuild_param_form(node)
        self.updating_node_form = False
        self.update_node_json_from_node(node)

    def refresh_selected_node_after_form_change(self, node):
        item = self.tree_widget.currentItem()
        if item:
            item.setText(0, node.get("name", node.get("uid", "")))
            item.setText(1, node.get("type", ""))
        graph_item = self.graph_view.node_items.get(node.get("uid"))
        if graph_item:
            graph_item.title_item.setPlainText(node.get("name", node.get("uid", "")))
            params = node.get("params") or {}
            detail = node.get("type", "")
            if params.get("action"):
                detail = f"{detail}: {params.get('action')}"
            elif params.get("condition"):
                detail = f"{detail}: {params.get('condition')}"
            graph_item.detail_item.setPlainText(detail)
        self.update_node_json_from_node(node)

    def update_node_json_from_node(self, node):
        self.node_json_edit.blockSignals(True)
        self.node_json_edit.setPlainText(json.dumps(self.clean_node_for_json(node), ensure_ascii=False, indent=2))
        self.node_json_edit.blockSignals(False)

    def clean_node_for_json(self, node):
        if isinstance(node, dict):
            return {
                key: self.clean_node_for_json(value)
                for key, value in node.items()
                if not str(key).startswith("_")
            }
        if isinstance(node, list):
            return [self.clean_node_for_json(item) for item in node]
        return node

    def scroll_property_to_top(self):
        QTimer.singleShot(0, lambda: self.property_scroll.verticalScrollBar().setValue(0))

    def apply_node_json(self, item=None):
        if self.is_current_tree_busy():
            return
        if item is None:
            item = self.tree_widget.currentItem()
        if not item:
            return
        uid = item.data(0, Qt.UserRole)
        old_node = self.node_by_uid.get(uid)
        if not old_node:
            return
        try:
            new_node = json.loads(self.node_json_edit.toPlainText() or "{}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Selected node JSON is invalid: {e}")
        if not isinstance(new_node, dict):
            raise ValueError("Selected node JSON must be an object")
        new_node["uid"] = uid
        old_node.clear()
        old_node.update(new_node)
        if item == self.tree_widget.currentItem():
            self.load_node_form(old_node)

    def default_node(self, node_type):
        node_type_spec = behavior_tree_node_type_spec(node_type)
        default_name = self.tr(node_type_spec.label) if node_type_spec else node_type
        node = {
            "uid": str(uuid.uuid4()),
            "type": node_type,
            "name": default_name,
            "comment": "",
        }
        if node_type in {"selector", "sequence"}:
            node["children"] = []
        elif node_type == "condition":
            node["params"] = {"condition": "templates_visible", "templates": []}
        elif node_type == "action":
            node["params"] = {"action": "drag_relative", "from_x": 0.5, "from_y": 0.8, "to_x": 0.5, "to_y": 0.2}
        elif node_type == "repeat_until":
            node["params"] = {"until": "success", "max_times": 3, "interval": 1}
            node["children"] = []
        elif node_type == "retry":
            node["params"] = {"times": 3, "interval": 1}
            node["children"] = []
        elif node_type == "timeout":
            node["params"] = {"seconds": 10, "interval": 0.5}
            node["children"] = []
        elif node_type == "wait":
            node["params"] = {"seconds": 1}
        elif node_type == "screenshot":
            node["params"] = {"name": "behavior_tree_screenshot"}
        return node

    def add_child_node(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        if not self.tree_data:
            return
        item = self.tree_widget.currentItem()
        if item is None:
            item = self.tree_widget.topLevelItem(0)
        if item is None:
            return
        try:
            self.apply_node_json()
        except Exception as e:
            self.notify_error(str(e))
            return
        uid = item.data(0, Qt.UserRole)
        parent_node = self.node_by_uid.get(uid)
        if parent_node is None:
            return
        child = self.default_node(self.node_type_combo.current_node_type())
        parent_node.setdefault("children", []).append(child)
        self.rebuild_tree_widget()
        self.select_node(child["uid"])

    def remove_selected_node(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        item = self.tree_widget.currentItem()
        if item is None or item.parent() is None:
            return
        try:
            self.apply_node_json()
        except Exception as e:
            self.notify_error(str(e))
            return
        uid = item.data(0, Qt.UserRole)
        parent_node = self.find_parent_node(uid)
        if not parent_node:
            return
        parent_node["children"] = [
            child for child in parent_node.get("children", [])
            if child.get("uid") != uid
        ]
        self.rebuild_tree_widget()
        self.select_node(parent_node.get("uid"))

    def copy_selected_node(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        item = self.tree_widget.currentItem()
        if item is None:
            return
        try:
            self.apply_node_json()
        except Exception as e:
            self.notify_error(str(e))
            return
        uid = item.data(0, Qt.UserRole)
        node = self.node_by_uid.get(uid)
        if node is None:
            return
        new_node = copy.deepcopy(node)
        self.regenerate_node_uids(new_node)
        new_node["name"] = f"{new_node.get('name', new_node.get('type', 'node'))} Copy"
        parent_node = self.find_parent_node(uid)
        if parent_node is None:
            self.tree_data["root"] = new_node
        else:
            children = parent_node.setdefault("children", [])
            index = next((i for i, child in enumerate(children) if child.get("uid") == uid), len(children) - 1)
            children.insert(index + 1, new_node)
        self.rebuild_tree_widget()
        self.select_node(new_node["uid"])

    def move_selected_node(self, direction):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        item = self.tree_widget.currentItem()
        if item is None or item.parent() is None:
            return
        try:
            self.apply_node_json()
        except Exception as e:
            self.notify_error(str(e))
            return
        uid = item.data(0, Qt.UserRole)
        parent_node = self.find_parent_node(uid)
        if not parent_node:
            return
        children = parent_node.get("children", [])
        index = next((i for i, child in enumerate(children) if child.get("uid") == uid), -1)
        new_index = index + direction
        if index < 0 or new_index < 0 or new_index >= len(children):
            return
        children[index], children[new_index] = children[new_index], children[index]
        self.rebuild_tree_widget()
        self.select_node(uid)

    def find_parent_node(self, child_uid):
        def visit(node):
            for child in node.get("children") or []:
                if child.get("uid") == child_uid:
                    return node
                found = visit(child)
                if found:
                    return found
            return None

        if not self.tree_data or not isinstance(self.tree_data.get("root"), dict):
            return None
        return visit(self.tree_data["root"])

    def select_node(self, uid):
        item = self.item_by_uid.get(uid)
        if item:
            self.tree_widget.setCurrentItem(item)
            self.tree_widget.scrollToItem(item)
        self.graph_view.select_uid(uid)

    def insert_template(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        template = self.template_combo.currentText()
        if not template:
            return
        try:
            node = json.loads(self.node_json_edit.toPlainText() or "{}")
            params = node.setdefault("params", {})
            params["template"] = template
            self.node_json_edit.setPlainText(json.dumps(node, ensure_ascii=False, indent=2))
        except Exception as e:
            self.notify_error(str(e))

    def create_tree(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        os.makedirs(self.tree_folder(), exist_ok=True)
        base_name = "behavior_tree"
        index = 1
        while True:
            path = os.path.join(self.tree_folder(), f"{base_name}_{index}.json")
            if not os.path.exists(path):
                break
            index += 1
        data = create_default_behavior_tree(f"行为树任务 {index}")
        self.write_tree(path, data)
        self.current_path = path
        og.task_manager.refresh_behavior_tree_tasks()
        self.reload_file_list()
        self.select_path(path)

    def copy_tree(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        if not self.tree_data:
            return
        source_name = os.path.splitext(os.path.basename(self.current_path))[0]
        index = 1
        while True:
            path = os.path.join(self.tree_folder(), f"{source_name}_copy_{index}.json")
            if not os.path.exists(path):
                break
            index += 1
        data = copy.deepcopy(self.tree_data)
        self.regenerate_uids(data)
        data["name"] = f"{data.get('name', source_name)} Copy"
        self.write_tree(path, data)
        self.current_path = path
        og.task_manager.refresh_behavior_tree_tasks()
        self.reload_file_list()
        self.select_path(path)

    def delete_tree(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return
        if not self.current_path:
            return
        w = MessageBox(self.tr("Delete Behavior Tree"), os.path.basename(self.current_path), self.window())
        if not w.exec():
            return
        path = self.current_path
        if os.path.exists(path):
            os.remove(path)
        og.task_manager.refresh_behavior_tree_tasks()
        self.current_path = None
        self.reload_file_list()

    def save_tree(self):
        if self.is_current_tree_busy():
            self.notify_error(self.tr("Stop the task before editing the behavior tree."))
            return False
        if not self.tree_data or not self.current_path:
            return False
        try:
            self.apply_node_json()
            ensure_tree_uid(self.tree_data)
            validate_behavior_tree(self.tree_data, og.task_manager.behavior_tree_loader.registry)
            self.write_tree(self.current_path, self.tree_data)
            og.task_manager.refresh_behavior_tree_tasks()
            self.set_tree_data(self.current_path, self.tree_data)
            return True
        except Exception as e:
            logger.error(f"Failed to save behavior tree {self.current_path}: {e}")
            self.notify_error(str(e))
            return False

    def refresh_tasks(self):
        og.task_manager.refresh_behavior_tree_tasks()
        self.reload_file_list()
        self.reload_templates()

    def run_selected_tree(self):
        if not self.current_path:
            return
        if not self.save_tree():
            return
        task = self.current_tree_task()
        if task:
            og.app.start_controller.start(task)
            self.update_run_buttons(task)

    def current_tree_task(self):
        if not self.current_path:
            return None
        tasks_by_path = getattr(og.task_manager.behavior_tree_loader, "tasks_by_path", None)
        if not tasks_by_path:
            return None
        return tasks_by_path.get(os.path.normpath(self.current_path))

    def stop_running_tree(self):
        task = self.current_tree_task()
        current_task = getattr(og.executor, "current_task", None)
        if task and hasattr(og.executor, "cancel_onetime_task"):
            og.executor.cancel_onetime_task(task)
        elif current_task is task and hasattr(og.executor, "stop_current_task"):
            og.executor.stop_current_task()
        elif task and hasattr(task, "disable"):
            task.disable()
        self.update_run_buttons(task)

    def on_task_changed(self, task):
        current = self.current_tree_task()
        if task is None or task is current:
            self.update_run_buttons(current)

    def update_run_buttons(self, task=None):
        task = task or self.current_tree_task()
        running = bool(task and task.running)
        queued = bool(task and task.enabled and not task.running)
        self.stop_button.setEnabled(running or queued)
        self.run_button.setEnabled(not running)
        self.set_editor_enabled(not (running or queued))

    def is_current_tree_busy(self):
        task = self.current_tree_task()
        return bool(task and (task.running or task.enabled))

    def set_editor_enabled(self, enabled):
        for widget in [
            self.new_button,
            self.copy_button,
            self.delete_button,
            self.save_button,
            self.name_edit,
            self.description_edit,
            self.node_type_combo,
            self.add_child_button,
            self.copy_node_button,
            self.remove_node_button,
            self.move_up_button,
            self.move_down_button,
            self.template_combo,
            self.insert_template_button,
            self.selected_node_name_edit,
            self.selected_node_type_combo,
            self.selected_node_enabled_check,
            self.selected_node_comment_edit,
            self.node_json_edit,
        ]:
            widget.setEnabled(enabled)
        for _name, (_spec, widget) in self.param_widgets.items():
            widget.setEnabled(enabled)

    def write_tree(self, path, data):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")

    def select_path(self, path):
        norm_path = os.path.normpath(path)
        for index in range(self.file_list.count()):
            item = self.file_list.item(index)
            if os.path.normpath(item.data(Qt.UserRole)) == norm_path:
                self.file_list.setCurrentItem(item)
                return

    def regenerate_uids(self, data):
        data["uid"] = str(uuid.uuid4())

        def visit(node):
            node["uid"] = str(uuid.uuid4())
            for child in node.get("children") or []:
                visit(child)

        if isinstance(data.get("root"), dict):
            visit(data["root"])

    def regenerate_node_uids(self, node):
        node["uid"] = str(uuid.uuid4())
        for child in node.get("children") or []:
            self.regenerate_node_uids(child)

    def on_node_status(self, task, event):
        if not self.tree_data or event.get("tree_uid") != self.tree_data.get("uid"):
            return
        uid = event.get("node_uid")
        item = self.item_by_uid.get(uid)
        if not item:
            return
        status = event.get("status", "")
        if uid == self.tree_data.get("root", {}).get("uid") and status == "running":
            self.clear_node_statuses()
        item.setText(2, status)
        color = {
            "running": QColor("#f2c94c"),
            "success": QColor("#27ae60"),
            "failure": QColor("#eb5757"),
            "error": QColor("#eb5757"),
            "skipped": QColor("#8a8a8a"),
        }.get(status, QColor("#ffffff"))
        for column in range(3):
            item.setBackground(column, color)
        self.graph_view.set_node_status(uid, status)
        self.tree_widget.scrollToItem(item)

    def clear_node_statuses(self):
        for item in self.item_by_uid.values():
            item.setText(2, "")
            for column in range(3):
                item.setData(column, Qt.BackgroundRole, None)
        self.graph_view.clear_statuses()

    def on_screenshot(self, task, name, frame):
        if self.tree_data and getattr(task, "tree_uid", None) == self.tree_data.get("uid"):
            self.last_screenshot_label.setText(name)
            self.set_screenshot_preview(frame)

    def set_screenshot_preview(self, frame):
        if frame is None:
            self.screenshot_preview.clear()
            return
        height, width = frame.shape[:2]
        if len(frame.shape) == 2:
            image = QImage(frame.data, width, height, frame.strides[0], QImage.Format_Grayscale8)
        else:
            rgb = frame[:, :, :3][:, :, ::-1].copy()
            image = QImage(rgb.data, width, height, rgb.strides[0], QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(image.copy())
        self.screenshot_preview.setPixmap(
            pixmap.scaled(360, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def notify_error(self, message):
        from ok.gui.util.app import show_info_bar
        show_info_bar(self.window(), message, title=self.tr("Error"), error=True)

    def update_error_label(self):
        errors = getattr(og.task_manager.behavior_tree_loader, "errors", {})
        if not errors:
            self.error_label.hide()
            self.error_label.setText("")
            return
        lines = [self.tr("Behavior tree load errors:")]
        for path, message in sorted(errors.items()):
            lines.append(f"{os.path.basename(path)}: {message}")
        self.error_label.setText("\n".join(lines))
        self.error_label.show()
