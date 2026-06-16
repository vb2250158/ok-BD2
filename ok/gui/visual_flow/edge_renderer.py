import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen

from ok.gui.visual_flow.visual_style import bool_style_value, markdown_label_enabled


def style_width(style, keys, fallback):
    for key in keys:
        if key not in style:
            continue
        value = str(style.get(key) or "").strip().lower()
        if value.endswith("px"):
            value = value[:-2]
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return fallback


def style_line_style(style, default="solid"):
    raw = (
        style.get("lineStyle")
        or style.get("line-style")
        or style.get("strokeStyle")
        or style.get("stroke-style")
        or style.get("style")
        or default
    )
    dasharray = style.get("stroke-dasharray") or style.get("strokeDasharray") or style.get("dashArray")
    normalized_dash = str(dasharray or "").strip().lower()
    if normalized_dash and normalized_dash not in {"0", "none", "solid"}:
        if normalized_dash in {"1", "1 1", "1,1", "2 2", "2,2"}:
            return Qt.DotLine
        return Qt.DashLine
    normalized = str(raw or "").strip().lower().replace("_", "-")
    if normalized in {"solid", "line"}:
        return Qt.SolidLine
    if normalized in {"dotted", "dot"}:
        return Qt.DotLine
    if normalized in {"dashed", "dash"}:
        return Qt.DashLine
    return Qt.SolidLine if default == "solid" else Qt.DashLine


class EdgeRenderer:
    def __init__(self, node_width, node_height, rank_gap):
        self.node_width = node_width
        self.node_height = node_height
        self.rank_gap = rank_gap

    def path(self, start_point, end_point, orientation, edge_visual=None):
        edge_visual = edge_visual or {}
        curve = self.normalized_edge_curve(edge_visual)
        if orientation == "loop-up":
            loop_x = max(start_point.x(), end_point.x()) + self.rank_gap * 1.6
            path = QPainterPath(start_point)
            if curve in {"straight", "linear"}:
                path.lineTo(end_point)
            else:
                path.cubicTo(QPointF(loop_x, start_point.y()), QPointF(loop_x, end_point.y()), end_point)
            return path

        path = QPainterPath(start_point)
        if curve in {"straight", "linear"}:
            path.lineTo(end_point)
        elif curve in {"step", "elbow", "orthogonal", "step-before", "step-after"}:
            self.add_step_edge_path(path, start_point, end_point, orientation, curve)
        elif orientation == "horizontal":
            mid_x = (start_point.x() + end_point.x()) / 2
            path.cubicTo(QPointF(mid_x, start_point.y()), QPointF(mid_x, end_point.y()), end_point)
        else:
            mid_y = (start_point.y() + end_point.y()) / 2
            path.cubicTo(QPointF(start_point.x(), mid_y), QPointF(end_point.x(), mid_y), end_point)
        return path

    @staticmethod
    def normalized_edge_curve(edge_visual):
        raw = (
            (edge_visual or {}).get("curve")
            or (edge_visual or {}).get("edgeCurve")
            or (edge_visual or {}).get("lineCurve")
            or (edge_visual or {}).get("interpolation")
            or "basis"
        )
        normalized = str(raw or "").strip().lower().replace("_", "-")
        aliases = {
            "basis": "basis",
            "bump": "basis",
            "bump-x": "basis",
            "bump-y": "basis",
            "cardinal": "basis",
            "catmull-rom": "basis",
            "curved": "basis",
            "cubic": "basis",
            "monotone": "basis",
            "monotone-x": "basis",
            "monotone-y": "basis",
            "natural": "basis",
            "linear": "linear",
            "line": "linear",
            "straight": "straight",
            "step": "step",
            "elbow": "elbow",
            "orthogonal": "orthogonal",
            "step-before": "step-before",
            "stepafter": "step-after",
            "step-after": "step-after",
        }
        return aliases.get(normalized, "basis")

    @staticmethod
    def add_step_edge_path(path, start_point, end_point, orientation, curve):
        if orientation == "horizontal":
            split_x = (start_point.x() + end_point.x()) / 2
            if curve == "step-before":
                split_x = start_point.x()
            elif curve == "step-after":
                split_x = end_point.x()
            path.lineTo(QPointF(split_x, start_point.y()))
            path.lineTo(QPointF(split_x, end_point.y()))
            path.lineTo(end_point)
            return
        split_y = (start_point.y() + end_point.y()) / 2
        if curve == "step-before":
            split_y = start_point.y()
        elif curve == "step-after":
            split_y = end_point.y()
        path.lineTo(QPointF(start_point.x(), split_y))
        path.lineTo(QPointF(end_point.x(), split_y))
        path.lineTo(end_point)

    def anchor_points(self, start, end):
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        if abs(dx) > abs(dy):
            if dx >= 0:
                return (
                    QPointF(start[0] + self.node_width / 2, start[1]),
                    QPointF(end[0] - self.node_width / 2, end[1]),
                    "horizontal",
                )
            return (
                QPointF(start[0] - self.node_width / 2, start[1]),
                QPointF(end[0] + self.node_width / 2, end[1]),
                "horizontal",
            )
        if dy < 0:
            return (
                QPointF(start[0] + self.node_width / 2, start[1]),
                QPointF(end[0] + self.node_width / 2, end[1]),
                "loop-up",
            )
        return (
            QPointF(start[0], start[1] + self.node_height / 2),
            QPointF(end[0], end[1] - self.node_height / 2),
            "vertical",
        )

    @staticmethod
    def anchor_points_for_rects(source_rect, target_rect):
        source_center = source_rect.center()
        target_center = target_rect.center()
        dx = target_center.x() - source_center.x()
        dy = target_center.y() - source_center.y()
        if abs(dx) > abs(dy):
            if dx >= 0:
                return (
                    QPointF(source_rect.right(), source_center.y()),
                    QPointF(target_rect.left(), target_center.y()),
                    "horizontal",
                )
            return (
                QPointF(source_rect.left(), source_center.y()),
                QPointF(target_rect.right(), target_center.y()),
                "horizontal",
            )
        if dy < 0:
            return (
                QPointF(source_center.x(), source_rect.top()),
                QPointF(target_center.x(), target_rect.bottom()),
                "loop-up",
            )
        return (
            QPointF(source_center.x(), source_rect.bottom()),
            QPointF(target_center.x(), target_rect.top()),
            "vertical",
        )

    @staticmethod
    def pen(edge_visual):
        color = QColor(str(edge_visual.get("color") or "#657180"))
        if not color.isValid():
            color = QColor("#657180")
        style = edge_visual.get("style") or "solid"
        width = style_width(
            edge_visual,
            ("width", "edgeWidth", "lineWidth", "strokeWidth", "stroke-width", "borderWidth", "border-width"),
            2,
        )
        if style in {"thick", "bold"}:
            width = max(width, 3)
        return QPen(color, width, style_line_style(edge_visual, default="solid"))

    @staticmethod
    def animated_pen(edge_visual, pen, animation_phase):
        if not EdgeRenderer.animation_enabled(edge_visual):
            return None
        speed = EdgeRenderer.animation_speed(edge_visual)
        animated_pen = QPen(pen)
        if animated_pen.style() == Qt.SolidLine:
            animated_pen.setStyle(Qt.CustomDashLine)
            animated_pen.setDashPattern([6, 4] if speed == "fast" else [8, 6])
        animated_pen.setDashOffset(animation_phase)
        return animated_pen, speed

    @staticmethod
    def animation_enabled(edge_visual):
        if not edge_visual:
            return False
        value = edge_visual.get("animate")
        return bool_style_value(value, False)

    @staticmethod
    def animation_speed(edge_visual):
        speed = str(edge_visual.get("animationSpeed") or edge_visual.get("animation") or "").strip().lower()
        if speed == "fast":
            return "fast"
        return "slow"

    @staticmethod
    def marker_geometry(path, at_end):
        percent = 1.0 if at_end else 0.0
        near_percent = 0.96 if at_end else 0.04
        point = path.pointAtPercent(percent)
        near = path.pointAtPercent(near_percent)
        direction = QPointF(point.x() - near.x(), point.y() - near.y())
        length = math.hypot(direction.x(), direction.y())
        if length <= 0.001:
            return None
        unit = QPointF(direction.x() / length, direction.y() / length)
        normal = QPointF(-unit.y(), unit.x())
        return point, unit, normal

    @staticmethod
    def tooltip(edge_visual):
        value = (edge_visual or {}).get("tooltip") or (edge_visual or {}).get("label")
        return str(value or "").strip()

    @classmethod
    def format_label(cls, label, edge_visual=None):
        edge_visual = edge_visual or {}
        text = " ".join(str(label or "").replace("\r\n", "\n").replace("\r", "\n").split())
        if "\n" in str(label or ""):
            text = str(label or "").replace("\r\n", "\n").replace("\r", "\n")
        max_chars = cls.int_option(edge_visual, "labelMaxChars", 48)
        line_chars = cls.int_option(edge_visual, "labelLineChars", 16)
        max_lines = cls.int_option(edge_visual, "labelMaxLines", 3)
        max_chars = max(8, max_chars)
        line_chars = max(6, line_chars)
        max_lines = max(1, max_lines)

        if len(text.replace("\n", "")) > max_chars:
            text = text[:max(0, max_chars - 3)].rstrip() + "..."

        wrapped = []
        for raw_line in text.split("\n"):
            wrapped.extend(cls.wrap_label_line(raw_line, line_chars))
        if len(wrapped) > max_lines:
            wrapped = wrapped[:max_lines]
            wrapped[-1] = wrapped[-1].rstrip(". ") + "..."
        return "\n".join(wrapped)

    @staticmethod
    def int_option(style, key, fallback):
        try:
            return int(style.get(key, fallback) or fallback)
        except (TypeError, ValueError):
            return fallback

    @staticmethod
    def wrap_label_line(text, line_chars):
        text = str(text or "").strip()
        if not text:
            return [""]
        lines = []
        current = ""
        for token in text.split(" "):
            if not token:
                continue
            while len(token) > line_chars:
                prefix = token[:line_chars]
                token = token[line_chars:]
                if current:
                    lines.append(current)
                    current = ""
                lines.append(prefix)
            candidate = f"{current} {token}".strip()
            if current and len(candidate) > line_chars:
                lines.append(current)
                current = token
            else:
                current = candidate
        if current:
            lines.append(current)
        return lines or [text]

    @staticmethod
    def markdown_enabled(edge_visual, text):
        return markdown_label_enabled(edge_visual, text)

    @staticmethod
    def label_position(edge_visual):
        edge_visual = edge_visual or {}
        value = None
        source_key = "labelPosition"
        for key in (
            "labelPosition",
            "labelAt",
            "labelRatio",
            "labelPercent",
            "labelAtPercent",
            "labelPositionRatio",
            "labelPositionPercent",
            "labelDistance",
        ):
            if edge_visual.get(key) not in (None, ""):
                value = edge_visual.get(key)
                source_key = key
                break
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized.endswith("%"):
                try:
                    return min(0.9, max(0.1, float(normalized[:-1].strip()) / 100.0))
                except (TypeError, ValueError):
                    return 0.5
            aliases = {
                "start": 0.25,
                "source": 0.25,
                "near-source": 0.25,
                "near source": 0.25,
                "quarter": 0.25,
                "first-quarter": 0.25,
                "first quarter": 0.25,
                "left": 0.25,
                "middle": 0.5,
                "center": 0.5,
                "centre": 0.5,
                "mid": 0.5,
                "end": 0.75,
                "target": 0.75,
                "near-target": 0.75,
                "near target": 0.75,
                "three-quarter": 0.75,
                "three quarter": 0.75,
                "third-quarter": 0.75,
                "third quarter": 0.75,
                "right": 0.75,
            }
            if normalized in aliases:
                return aliases[normalized]
        try:
            ratio = float(value)
            if abs(ratio) > 1 and (abs(ratio) <= 100 or "percent" in source_key.lower()):
                ratio /= 100.0
            return min(0.9, max(0.1, ratio))
        except (TypeError, ValueError):
            return 0.5

    @staticmethod
    def label_offset(edge_visual):
        edge_visual = edge_visual or {}
        offset = edge_visual.get("labelOffset")
        if isinstance(offset, (list, tuple)) and len(offset) >= 2:
            try:
                return float(offset[0]), float(offset[1])
            except (TypeError, ValueError):
                pass
        if isinstance(offset, dict):
            try:
                return float(offset.get("x", 0) or 0), float(offset.get("y", 0) or 0)
            except (TypeError, ValueError):
                pass
        try:
            return float(edge_visual.get("labelOffsetX", 0) or 0), float(edge_visual.get("labelOffsetY", 0) or 0)
        except (TypeError, ValueError):
            return 0, 0

    @classmethod
    def label_side_offset(cls, path, position, edge_visual):
        side = cls.normalized_label_side(edge_visual)
        if not side:
            return 0, 0
        before = path.pointAtPercent(max(0.0, position - 0.02))
        after = path.pointAtPercent(min(1.0, position + 0.02))
        dx = after.x() - before.x()
        dy = after.y() - before.y()
        length = math.hypot(dx, dy)
        if length <= 0.001:
            return 0, 0
        normal_x = -(dy / length)
        normal_y = dx / length
        distance = cls.label_side_distance(edge_visual)
        if side in {"below", "right", "outside"}:
            return normal_x * distance, normal_y * distance
        if side in {"above", "left", "inside"}:
            return -normal_x * distance, -normal_y * distance
        return 0, 0

    @staticmethod
    def normalized_label_side(edge_visual):
        edge_visual = edge_visual or {}
        value = (
            edge_visual.get("labelSide")
            or edge_visual.get("labelPlacement")
            or edge_visual.get("labelAlign")
            or edge_visual.get("labelLane")
        )
        normalized = str(value or "").strip().lower().replace("_", "-").replace(" ", "-")
        aliases = {
            "above": "above",
            "top": "above",
            "north": "above",
            "up": "above",
            "below": "below",
            "bottom": "below",
            "south": "below",
            "down": "below",
            "left": "left",
            "west": "left",
            "right": "right",
            "east": "right",
            "inside": "inside",
            "inner": "inside",
            "outside": "outside",
            "outer": "outside",
            "line": "",
            "center": "",
            "middle": "",
            "none": "",
        }
        return aliases.get(normalized, normalized if normalized in {"above", "below", "left", "right", "inside", "outside"} else "")

    @staticmethod
    def label_side_distance(edge_visual):
        for key in ("labelDistanceFromLine", "labelLineGap", "labelGap"):
            value = (edge_visual or {}).get(key)
            if value in (None, ""):
                continue
            try:
                return max(0.0, float(value))
            except (TypeError, ValueError):
                continue
        return 18.0

    @staticmethod
    def label_color(edge_visual, key, fallback):
        color = QColor(str((edge_visual or {}).get(key) or fallback))
        return color if color.isValid() else QColor(fallback)
