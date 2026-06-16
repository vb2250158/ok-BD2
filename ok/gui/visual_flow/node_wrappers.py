from ok.gui.visual_flow.visual_style import (
    EdgeVisualStyleCompiler,
    assignment_values_from_source,
    bool_style_value,
    first_style_value,
    parse_style_string,
    split_class_value,
)


class NodeWrapper:
    """Node plus its position inside a concrete visual flow structure."""

    def __init__(self, flow_data, node_data):
        self.flow_data = flow_data
        self.node = node_data

    @property
    def uid(self):
        return self.node.uid

    def get(self, key, default=None):
        return self.node.get(key, default)

    def children(self):
        return []

    def outgoing_uids(self):
        return []

    def edge_minlen(self, target_uid):
        return 1


class BehaviorTreeNodeWrapper(NodeWrapper):
    """Wrapper for behavior-tree parent/child structure."""

    def children(self):
        wrappers = []
        for child in self.node.data.get("children") or []:
            wrapper = self.flow_data.wrapper_for_raw_node(child)
            if wrapper:
                wrappers.append(wrapper)
        return wrappers

    def outgoing_uids(self):
        return [wrapper.uid for wrapper in self.children()]


class FlowChartNodeWrapper(NodeWrapper):
    """Wrapper for flow-chart node/edge structure."""

    EXPLICIT_LABEL_KEYS = ("label", "text", "name")
    TEMPLATE_LABEL_KEYS = ("template", "feature", "source_template", "from_template", "target_template", "to_template")
    TEMPLATE_LIST_LABEL_KEYS = ("templates", "all", "any", "none")

    @property
    def position(self):
        position = self.node.data.get("position") or {}
        return position.get("x"), position.get("y")

    def outgoing_uids(self):
        return [
            edge.get("to")
            for edge in self.flow_data.edges
            if edge.get("from") == self.uid and edge.get("to")
        ]

    def outgoing_edges(self):
        return [
            edge
            for edge in self.flow_data.edges
            if edge.get("from") == self.uid and edge.get("to")
        ]

    def edge_label(self, target_uid):
        visual = self.edge_visual(target_uid)
        return visual.get("label", "")

    def edge_visual(self, target_uid):
        edge = self.edge_to(target_uid) or {}
        branch = self.branch_to(target_uid) or {}
        style = self.edge_style_data(edge, branch)
        label = self.edge_label_from_data(edge, branch)
        return {
            "label": label,
            "tooltip": style.get("tooltip") or style.get("toolTip") or style.get("title") or self.edge_tooltip_from_data(edge, branch, label),
            "style": self.edge_style_from_data(edge, branch, style),
            "color": self.edge_color_from_data(style),
            "minlen": self.edge_minlen_from_data(style),
            "head": self.edge_marker_from_data(edge, branch, style, "head"),
            "tail": self.edge_marker_from_data(edge, branch, style, "tail"),
            "labelColor": style.get("labelColor") or style.get("labelTextColor") or style.get("textColor"),
            "labelBackground": style.get("labelBackground") or style.get("labelBgColor") or style.get("backgroundColor"),
            "labelBorderColor": style.get("labelBorderColor") or style.get("borderColor"),
            "labelPosition": self.first_style_value(
                style,
                (
                    "labelPosition",
                    "labelAt",
                    "labelRatio",
                    "labelPercent",
                    "labelAtPercent",
                    "labelPositionRatio",
                    "labelPositionPercent",
                    "labelDistance",
                ),
            ),
            "labelOffset": style.get("labelOffset"),
            "labelOffsetX": style.get("labelOffsetX"),
            "labelOffsetY": style.get("labelOffsetY"),
            "labelSide": style.get("labelSide") or style.get("labelPlacement") or style.get("labelAlign") or style.get("labelLane"),
            "labelDistanceFromLine": style.get("labelDistanceFromLine") or style.get("labelLineGap") or style.get("labelGap"),
            "width": style.get("width"),
            "edgeWidth": style.get("edgeWidth"),
            "lineWidth": style.get("lineWidth"),
            "strokeWidth": style.get("strokeWidth"),
            "stroke-width": style.get("stroke-width"),
            "borderWidth": style.get("borderWidth"),
            "border-width": style.get("border-width"),
            "strokeDasharray": style.get("strokeDasharray"),
            "stroke-dasharray": style.get("stroke-dasharray"),
            "dashArray": style.get("dashArray"),
            "markdown": style.get("markdown"),
            "markdownLabel": style.get("markdownLabel"),
            "labelMarkdown": style.get("labelMarkdown"),
            "htmlLabel": style.get("htmlLabel"),
            "curve": style.get("curve") or style.get("edgeCurve") or style.get("lineCurve") or style.get("interpolation"),
            "animate": self.edge_animation_enabled(style),
            "animation": self.edge_animation_value(style),
            "animationSpeed": self.edge_animation_speed(style),
        }

    def edge_minlen(self, target_uid):
        edge = self.edge_to(target_uid) or {}
        branch = self.branch_to(target_uid) or {}
        return self.edge_minlen_from_data(self.edge_style_data(edge, branch))

    def edge_to(self, target_uid):
        for edge in self.outgoing_edges():
            if edge.get("to") == target_uid:
                return edge
        return None

    def branch_to(self, target_uid):
        if self.node.node_type == "flow_choice":
            for branch in self.node.data.get("branches") or []:
                if isinstance(branch, dict) and branch.get("to") == target_uid:
                    return branch
        return None

    def edge_label_from_data(self, edge, branch):
        for data in (edge, branch):
            label = self.explicit_label(data)
            if label:
                return label
        assigned_label = self.assigned_edge_label(edge)
        if assigned_label:
            return assigned_label
        for data in (edge, branch):
            label = self.template_label(data)
            if label:
                return label
            label = self.note_label(data)
            if label:
                return label
        for data in (edge, branch):
            if data.get("condition"):
                return str(data.get("condition"))
        if branch:
            return "else"
        return ""

    def edge_tooltip_from_data(self, edge, branch, label=""):
        for data in (edge, branch):
            tooltip = self.explicit_tooltip(data)
            if tooltip:
                return tooltip
        for data in (edge, branch):
            note = self.note_label(data)
            if note:
                return note
        return str(label or "")

    def edge_style_from_data(self, edge, branch, style_data=None):
        style_data = style_data or self.edge_style_data(edge, branch)
        style = style_data.get("style") or style_data.get("lineStyle")
        normalized = str(style or "").strip().lower().replace("_", "-")
        if normalized in {"dashed", "dash", "dotted", "dot", "thick", "bold", "hidden", "invisible"}:
            return normalized
        if (edge and not self.is_enabled(edge)) or (branch and not self.is_enabled(branch)):
            return "dashed"
        return "solid"

    def edge_color_from_data(self, style_data):
        color = style_data.get("color") or style_data.get("lineColor") or style_data.get("stroke")
        return str(color or "")

    def edge_minlen_from_data(self, style_data):
        value = (
            style_data.get("minlen")
            or style_data.get("minLength")
            or style_data.get("rankSpan")
            or style_data.get("length")
        )
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return 1

    def edge_marker_from_data(self, edge, branch, style_data, end):
        marker = self.marker_value(style_data, end)
        normalized = self.normalize_marker(marker)
        if normalized == "both":
            return "arrow"
        if normalized:
            return normalized
        if end == "tail" and self.is_bidirectional(edge, branch):
            return "arrow"
        if end == "head":
            return "arrow"
        return "none"

    def marker_value(self, style_data, end):
        if end == "head":
            return (
                style_data.get("head")
                or style_data.get("arrowHead")
                or style_data.get("markerEnd")
                or style_data.get("arrow")
                or style_data.get("arrowType")
            )
        return (
            style_data.get("tail")
            or style_data.get("arrowTail")
            or style_data.get("markerStart")
        )

    @staticmethod
    def normalize_marker(value):
        return EdgeVisualStyleCompiler.normalize_marker(value)

    def is_bidirectional(self, edge, branch):
        style_data = self.edge_style_data(edge, branch)
        value = (
            style_data.get("bidirectional")
            or style_data.get("twoWay")
            or style_data.get("both")
            or style_data.get("arrowType")
            or style_data.get("arrow")
        )
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in {"1", "true", "yes", "y", "both", "bidirectional"}

    def edge_style_data(self, edge, branch):
        style = {}
        self.merge_default_edge_styles(style)
        self.merge_link_index_style(style, edge)
        self.merge_edge_class_styles(style, edge, branch)
        self.merge_assigned_edge_label_style(style, edge)
        for data in (edge, branch):
            self.merge_style_source(style, data)
            if isinstance(data, dict):
                self.merge_style_source(style, data.get("visual"))
        return style

    def merge_link_index_style(self, target, edge):
        index = self.edge_index(edge)
        assignment_keys = self.edge_assignment_keys(edge)
        if index is None and not assignment_keys:
            return
        flow_data = self.flow_data.data if hasattr(self.flow_data, "data") else {}
        if not isinstance(flow_data, dict):
            return
        for source in self.link_style_sources(flow_data, index, assignment_keys):
            self.merge_style_source(target, source)
            if isinstance(source, dict):
                self.merge_style_source(target, source.get("style"))

    def edge_index(self, edge):
        if not isinstance(edge, dict):
            return None
        for index, candidate in enumerate(self.flow_data.edges):
            if candidate is edge:
                return index
            if candidate.get("from") == edge.get("from") and candidate.get("to") == edge.get("to"):
                return index
        return None

    @classmethod
    def link_style_sources(cls, flow_data, index, assignment_keys=None):
        sources = []
        for key in ("linkStyles", "link_styles", "edgeStylesByIndex", "edge_styles_by_index"):
            value = flow_data.get(key)
            if value is None:
                continue
            sources.extend(cls.link_style_sources_from_value(value, index, assignment_keys))
        value = flow_data.get("linkStyle")
        if value is not None:
            sources.extend(cls.link_style_sources_from_value(value, index, assignment_keys))
        return sources

    @classmethod
    def link_style_sources_from_value(cls, value, index, assignment_keys=None):
        assignment_keys = assignment_keys or []
        if isinstance(value, list):
            source = value[index] if index is not None and index < len(value) else None
            return [source] if source is not None else []
        if isinstance(value, dict):
            candidates = []
            keys = []
            if index is not None:
                keys.extend([str(index), index, f"#{index}"])
            keys.extend(assignment_keys)
            keys.extend(["*", "default"])
            for key in keys:
                if key in value:
                    candidates.append(value[key])
            return candidates
        return []

    def merge_default_edge_styles(self, target):
        flow_data = self.flow_data.data if hasattr(self.flow_data, "data") else {}
        if not isinstance(flow_data, dict):
            return

        class_defs = {}
        for key in ("edgeClassDefs", "edge_class_defs", "linkClassDefs", "linkStyleDefs"):
            value = flow_data.get(key)
            if isinstance(value, dict):
                class_defs.update(value)
        for class_name in ("default", "*"):
            class_style = class_defs.get(class_name)
            if class_style is None:
                continue
            self.merge_style_source(target, class_style)
            if isinstance(class_style, dict):
                self.merge_style_source(target, class_style.get("style"))

        for source in self.default_edge_style_sources(flow_data):
            self.merge_style_source(target, source)
            if isinstance(source, dict):
                self.merge_style_source(target, source.get("style"))

    @staticmethod
    def default_edge_style_sources(flow_data):
        containers = [flow_data]
        for key in ("metadata", "visual"):
            value = flow_data.get(key)
            if isinstance(value, dict):
                containers.append(value)

        for container in containers:
            for key in ("edgeDefaults", "edge_defaults", "defaultEdgeStyle", "edgeStyle", "edge_style", "linkStyle"):
                value = container.get(key)
                if value is not None:
                    yield value

    def merge_edge_class_styles(self, target, edge, branch):
        flow_data = self.flow_data.data if hasattr(self.flow_data, "data") else {}
        class_defs = {}
        if isinstance(flow_data, dict):
            for key in ("edgeClassDefs", "edge_class_defs", "linkClassDefs", "linkStyleDefs"):
                value = flow_data.get(key)
                if isinstance(value, dict):
                    class_defs.update(value)
        if not class_defs:
            return
        for class_name in self.class_names(edge, branch):
            class_style = class_defs.get(class_name)
            if class_style is None:
                continue
            self.merge_style_source(target, class_style)
            if isinstance(class_style, dict):
                self.merge_style_source(target, class_style.get("style"))

    @classmethod
    def merge_style_source(cls, target, source):
        EdgeVisualStyleCompiler.merge_style_source(target, source)

    @staticmethod
    def parse_style_string(style):
        return parse_style_string(style)

    @staticmethod
    def first_style_value(source, keys):
        return first_style_value(source, keys)

    def class_names(self, edge, branch):
        values = []
        for data in (edge, branch):
            if not isinstance(data, dict):
                continue
            for key in ("class", "className", "class_name", "classes"):
                value = data.get(key)
                if value:
                    values.append(value)
            visual = data.get("visual")
            if isinstance(visual, dict):
                for key in ("class", "className", "class_name", "classes"):
                    value = visual.get(key)
                    if value:
                        values.append(value)
        values.extend(self.assigned_edge_classes(edge))
        names = []
        for value in values:
            names.extend(self.split_class_value(value))
        return names

    def assigned_edge_classes(self, edge):
        flow_data = self.flow_data.data if hasattr(self.flow_data, "data") else {}
        if not isinstance(flow_data, dict) or not isinstance(edge, dict):
            return []
        values = []
        for key in (
            "edgeClassAssignments",
            "edge_class_assignments",
            "linkClassAssignments",
            "link_class_assignments",
            "edgeClasses",
            "edge_classes",
            "linkClasses",
            "link_classes",
        ):
            values.extend(self.assigned_edge_classes_from_value(edge, flow_data.get(key)))
        return values

    def assigned_edge_classes_from_value(self, edge, assignments):
        return assignment_values_from_source(
            self.edge_assignment_keys(edge),
            assignments,
            ("edges", "links", "targets", "ids"),
        )

    def edge_assignment_keys(self, edge):
        source = str(edge.get("from") or "")
        target = str(edge.get("to") or "")
        index = self.edge_index(edge)
        keys = []
        for key in ("uid", "id", "key", "name"):
            value = str(edge.get(key) or "").strip()
            if value:
                keys.extend([value, f"edge:{value}", f"link:{value}", f"#{value}"])
        keys.extend([
            f"{source}->{target}",
            f"{source}-->{target}",
            f"{source}=>{target}",
            f"{source}:{target}",
        ])
        if index is not None:
            keys.extend([str(index), f"#{index}", f"link:{index}", f"edge:{index}"])
        unique_keys = []
        for key in keys:
            if key and key not in unique_keys:
                unique_keys.append(key)
        return unique_keys

    def assigned_edge_label(self, edge):
        label = self.label_from_assignment_value(self.assigned_edge_label_source(edge))
        return label

    def assigned_edge_label_source(self, edge):
        flow_data = self.flow_data.data if hasattr(self.flow_data, "data") else {}
        if not isinstance(flow_data, dict) or not isinstance(edge, dict):
            return None
        for key in (
            "edgeLabels",
            "edge_labels",
            "linkLabels",
            "link_labels",
            "edgeAnnotations",
            "edge_annotations",
            "linkAnnotations",
            "link_annotations",
        ):
            value = self.assigned_edge_label_source_from_value(edge, flow_data.get(key))
            if value not in (None, ""):
                return value
        return None

    def assigned_edge_label_from_value(self, edge, assignments):
        return self.label_from_assignment_value(self.assigned_edge_label_source_from_value(edge, assignments))

    def assigned_edge_label_source_from_value(self, edge, assignments):
        keys = self.edge_assignment_keys(edge)
        if isinstance(assignments, dict):
            for key in keys:
                if key in assignments:
                    return assignments.get(key)
            return None
        if isinstance(assignments, list):
            for item in assignments:
                if isinstance(item, dict):
                    label = (
                        item.get("label")
                        or item.get("text")
                        or item.get("note")
                        or item.get("comment")
                        or item.get("description")
                        or item.get("annotation")
                    )
                    target_value = item.get("edge") or item.get("link") or item.get("edges") or item.get("links") or item.get("targets") or item.get("ids")
                    if any(target in keys for target in self.split_class_value(target_value)):
                        return item if label else None
                elif isinstance(item, str):
                    for key in keys:
                        prefix = f"{key} "
                        if item.startswith(prefix):
                            return item[len(prefix):].strip()
            return None
        return None

    def merge_assigned_edge_label_style(self, target, edge):
        source = self.assigned_edge_label_source(edge)
        if not isinstance(source, dict):
            return
        self.merge_style_source(target, source)
        self.merge_style_source(target, source.get("style"))

    @staticmethod
    def label_from_assignment_value(value):
        if isinstance(value, dict):
            for key in ("label", "text", "note", "comment", "description", "annotation"):
                if value.get(key):
                    return str(value.get(key))
            return ""
        if value in (None, ""):
            return ""
        return str(value)

    @staticmethod
    def split_class_value(value):
        return split_class_value(value)

    @classmethod
    def edge_animation_enabled(cls, style_data):
        return EdgeVisualStyleCompiler.edge_animation_enabled(style_data)

    @classmethod
    def edge_animation_value(cls, style_data):
        return EdgeVisualStyleCompiler.edge_animation_value(style_data)

    @classmethod
    def edge_animation_speed(cls, style_data):
        return EdgeVisualStyleCompiler.edge_animation_speed(style_data)

    @classmethod
    def edge_animation_enabled_from_flag(cls, style_data):
        return EdgeVisualStyleCompiler.edge_animation_enabled_from_flag(style_data)

    @staticmethod
    def bool_style_value(value, default=False):
        return bool_style_value(value, default)

    def visual_value(self, edge, branch, key):
        for data in (edge, branch):
            if key in data:
                return data.get(key)
            visual = data.get("visual")
            if isinstance(visual, dict) and key in visual:
                return visual.get(key)
        return None

    @staticmethod
    def is_enabled(data):
        return bool(data.get("enabled", True))

    def explicit_label(self, data):
        for key in self.EXPLICIT_LABEL_KEYS:
            value = data.get(key)
            if value:
                return str(value)
        return ""

    @staticmethod
    def explicit_tooltip(data):
        if not isinstance(data, dict):
            return ""
        visual = data.get("visual") if isinstance(data.get("visual"), dict) else {}
        for source in (data, visual):
            for key in ("tooltip", "toolTip", "title", "fullLabel", "full_label"):
                value = source.get(key) if isinstance(source, dict) else ""
                if value:
                    return " ".join(str(value).split())
        return ""

    def note_label(self, data):
        for key in ("note", "comment", "description", "annotation"):
            value = data.get(key)
            if value:
                return self.human_note_label(value)
        visual = data.get("visual") if isinstance(data, dict) else None
        if isinstance(visual, dict):
            for key in ("note", "comment", "description", "annotation"):
                value = visual.get(key)
                if value:
                    return self.human_note_label(value)
        return ""

    @staticmethod
    def human_note_label(value):
        text = str(value or "").strip()
        if not text:
            return ""
        return " ".join(text.split())

    def template_label(self, data):
        for key in self.TEMPLATE_LABEL_KEYS:
            value = data.get(key)
            if value:
                return self.human_template_label(value)
        for key in self.TEMPLATE_LIST_LABEL_KEYS:
            value = data.get(key)
            if value:
                return self.human_template_label(value)
        return ""

    def human_template_label(self, value):
        if isinstance(value, (list, tuple, set)):
            labels = [self.human_template_label(item) for item in value]
            labels = [label for label in labels if label]
            if len(labels) > 2:
                return " / ".join(labels[:2]) + " ..."
            return " / ".join(labels)
        text = str(value or "").strip()
        if not text:
            return ""
        for separator in ("_", "/", "\\"):
            if separator in text:
                text = text.rsplit(separator, 1)[-1]
        return text
