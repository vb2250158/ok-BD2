import re
from dataclasses import dataclass

from ok.gui.visual_flow.visual_style import merge_visual_style, split_class_value


@dataclass(frozen=True)
class RenderNodeSpec:
    wrapper: object
    index: int
    x: float
    y: float

    @property
    def uid(self):
        return self.wrapper.uid

    @property
    def center(self):
        return self.x, self.y


@dataclass(frozen=True)
class RenderEdgeSpec:
    source_uid: str
    target_uid: str
    visual: dict


@dataclass(frozen=True)
class RenderGroupSpec:
    label: str
    uids: tuple
    style: dict
    explicit: bool = True


@dataclass(frozen=True)
class RenderVisualEdgeSpec:
    source: str
    target: str
    visual: dict


@dataclass(frozen=True)
class DiagramNoteSpec:
    data: dict
    visible: bool


@dataclass(frozen=True)
class FlowChartRenderModel:
    nodes: tuple = ()
    edges: tuple = ()
    groups: tuple = ()
    visual_edges: tuple = ()
    diagram_note: DiagramNoteSpec | None = None

    @classmethod
    def from_flow_data(cls, flow_data, nodes, positions):
        nodes = list(nodes or [])
        node_specs = tuple(
            RenderNodeSpec(node, index, *positions[node.uid])
            for index, node in enumerate(nodes, start=1)
            if node.uid in positions
        )
        return cls(
            nodes=node_specs,
            edges=tuple(cls.node_edge_specs(nodes)),
            groups=tuple(cls.group_specs(flow_data, nodes)),
            visual_edges=tuple(cls.visual_edge_specs(flow_data)),
            diagram_note=cls.diagram_note_spec(flow_data),
        )

    @staticmethod
    def node_edge_specs(nodes):
        for node in nodes:
            for target_uid in node.outgoing_uids():
                visual = node.edge_visual(target_uid) if hasattr(node, "edge_visual") else {}
                yield RenderEdgeSpec(str(node.uid), str(target_uid), dict(visual or {}))

    @classmethod
    def group_specs(cls, flow_data, nodes):
        explicit_labels = set()
        for label, uids, style in cls.explicit_group_specs(flow_data):
            explicit_labels.add(label)
            yield RenderGroupSpec(str(label), tuple(uids), dict(style or {}), True)

        grouped_uids = {}
        for node in nodes or []:
            label = cls.group_label_for_node(node)
            if label and label not in explicit_labels:
                grouped_uids.setdefault(label, []).append(node.uid)
        for label, uids in grouped_uids.items():
            yield RenderGroupSpec(str(label), tuple(uids), {}, False)

    @classmethod
    def diagram_note_spec(cls, flow_data):
        data = cls.flow_dict(flow_data)
        visible = cls.param_bool(data.get("diagramNoteVisible"), False)
        if not visible:
            return None
        if not (data.get("diagramNoteTitle") or data.get("diagramNote") or data.get("name") or data.get("description")):
            return None
        return DiagramNoteSpec(data, True)

    @classmethod
    def visual_edge_specs(cls, flow_data):
        data = cls.flow_dict(flow_data)
        if not isinstance(data, dict):
            return []
        specs = []
        for key in ("visualEdges", "visual_edges", "groupEdges", "group_edges", "subgraphEdges", "subgraph_edges"):
            value = data.get(key)
            if value:
                specs.extend(cls.visual_edge_specs_from_value(value))
        return [
            RenderVisualEdgeSpec(
                cls.visual_edge_endpoint(edge, ("from", "source", "start")),
                cls.visual_edge_endpoint(edge, ("to", "target", "end")),
                cls.visual_edge_style(edge),
            )
            for edge in specs
            if cls.visual_edge_endpoint(edge, ("from", "source", "start"))
            and cls.visual_edge_endpoint(edge, ("to", "target", "end"))
        ]

    @classmethod
    def visual_edge_specs_from_value(cls, value):
        if isinstance(value, dict):
            specs = []
            for key, spec in value.items():
                if isinstance(spec, dict):
                    merged = dict(spec)
                    cls.merge_visual_edge_key(merged, key)
                    specs.append(merged)
                elif isinstance(spec, str):
                    specs.append({"from": key, "to": spec})
            return specs
        if isinstance(value, list):
            specs = []
            for item in value:
                if isinstance(item, dict):
                    specs.append(dict(item))
                elif isinstance(item, str):
                    parsed = cls.visual_edge_from_string(item)
                    if parsed:
                        specs.append(parsed)
            return specs
        if isinstance(value, str):
            parsed = cls.visual_edge_from_string(value)
            return [parsed] if parsed else []
        return []

    @staticmethod
    def merge_visual_edge_key(target, key):
        if not key:
            return
        parsed = FlowChartRenderModel.visual_edge_from_string(str(key))
        if not parsed:
            return
        target.setdefault("from", parsed.get("from"))
        target.setdefault("to", parsed.get("to"))
        target.setdefault("label", parsed.get("label"))

    @staticmethod
    def visual_edge_from_string(text):
        match = re.match(r"^\s*(.+?)\s*(-{1,2}>|-->|=>)\s*(.+?)\s*$", str(text or ""))
        if not match:
            return None
        source = match.group(1).strip()
        target = match.group(3).strip()
        label = ""
        label_match = re.match(r"^\|(.+?)\|\s*(.+)$", target)
        if label_match:
            label = label_match.group(1).strip()
            target = label_match.group(2).strip()
        return {"from": source, "to": target, "label": label}

    @staticmethod
    def visual_edge_endpoint(edge, keys):
        for key in keys:
            value = edge.get(key) if isinstance(edge, dict) else None
            if value not in (None, ""):
                return str(value).strip()
        return ""

    @staticmethod
    def visual_edge_style(edge):
        style = {}
        merge_visual_style(style, edge)
        merge_visual_style(style, edge.get("visual") if isinstance(edge, dict) else None)
        if "label" not in style:
            for key in ("text", "note", "comment", "description", "annotation"):
                if edge.get(key):
                    style["label"] = edge.get(key)
                    break
        style.setdefault("style", "dashed")
        style.setdefault("labelPosition", "middle")
        return style

    @classmethod
    def explicit_group_specs(cls, flow_data):
        data = cls.flow_dict(flow_data)
        if not isinstance(data, dict):
            return []
        specs = []
        for key in ("subgraphs", "subgraph", "groups", "clusters"):
            value = data.get(key)
            if value:
                specs.extend(cls.group_specs_from_value(value, data))
        return specs

    @classmethod
    def group_specs_from_value(cls, value, flow_data=None):
        if isinstance(value, dict):
            specs = []
            for key, spec in value.items():
                if isinstance(spec, dict):
                    merged = dict(spec)
                    cls.set_group_key_defaults(merged, key)
                    specs.extend(cls.flatten_group_spec(merged, flow_data))
                else:
                    specs.extend(cls.flatten_group_spec({
                        "id": key,
                        "label": key,
                        "nodes": spec,
                    }, flow_data))
            return [spec for spec in specs if spec]
        if isinstance(value, list):
            specs = []
            for item in value:
                specs.extend(cls.flatten_group_spec(item, flow_data))
            return [spec for spec in specs if spec]
        return []

    @staticmethod
    def set_group_key_defaults(target, key):
        target.setdefault("id", key)
        if not (target.get("label") or target.get("title") or target.get("name")):
            target["label"] = key

    @classmethod
    def flatten_group_spec(cls, spec, flow_data=None):
        if not isinstance(spec, dict):
            return []
        child_specs = []
        child_nodes = []
        for child in cls.child_group_values(spec):
            flattened = cls.group_specs_from_value(child, flow_data)
            child_specs.extend(flattened)
            for _label, nodes, _style in flattened:
                child_nodes.extend(nodes)
        normalized = cls.normalize_group_spec(spec, flow_data, child_nodes)
        specs = []
        if normalized:
            specs.append(normalized)
        specs.extend(child_specs)
        return specs

    @staticmethod
    def child_group_values(spec):
        values = []
        for key in ("subgraphs", "subgraph", "groups", "clusters"):
            value = spec.get(key)
            if value:
                values.append(value)
        raw_children = spec.get("children")
        child_groups = []
        if isinstance(raw_children, dict):
            for key, value in raw_children.items():
                if isinstance(value, dict):
                    merged = dict(value)
                    FlowChartRenderModel.set_group_key_defaults(merged, key)
                    child_groups.append(merged)
        elif isinstance(raw_children, list):
            child_groups = [child for child in raw_children if isinstance(child, dict)]
        if child_groups:
            values.append(child_groups)
        return values

    @classmethod
    def normalize_group_spec(cls, spec, flow_data=None, child_nodes=None):
        if not isinstance(spec, dict):
            return None
        label = (
            spec.get("label")
            or spec.get("title")
            or spec.get("name")
            or spec.get("id")
        )
        raw_nodes = (
            spec.get("nodes")
            or spec.get("uids")
            or spec.get("members")
        )
        if raw_nodes is None and not cls.child_group_values(spec):
            raw_nodes = spec.get("children")
        if isinstance(raw_nodes, str):
            nodes = [item.strip() for item in raw_nodes.replace(",", " ").split() if item.strip()]
        elif isinstance(raw_nodes, (list, tuple, set)):
            nodes = [str(item).strip() for item in raw_nodes if str(item).strip()]
        else:
            nodes = []
        for uid in child_nodes or []:
            if uid not in nodes:
                nodes.append(uid)
        if not label or not nodes:
            return None
        style = cls.group_style_for_spec(spec, flow_data)
        return str(label), nodes, style

    @classmethod
    def group_style_for_spec(cls, spec, flow_data=None):
        style = {}
        class_defs = cls.group_class_defs(flow_data)
        for name in ("default", "*"):
            if name in class_defs:
                merge_visual_style(style, class_defs[name])
        for class_name in cls.group_class_names(spec, flow_data):
            class_style = class_defs.get(class_name)
            if class_style is not None:
                merge_visual_style(style, class_style)
        merge_visual_style(style, spec)
        return style

    @staticmethod
    def group_class_defs(flow_data):
        data = flow_data if isinstance(flow_data, dict) else {}
        class_defs = {}
        for key in (
            "groupClassDefs",
            "group_class_defs",
            "subgraphClassDefs",
            "subgraph_class_defs",
            "clusterClassDefs",
            "cluster_class_defs",
        ):
            value = data.get(key)
            if isinstance(value, dict):
                class_defs.update(value)
        return class_defs

    @classmethod
    def group_class_names(cls, spec, flow_data=None):
        raw_values = []
        for source in (
            spec,
            spec.get("visual") if isinstance(spec.get("visual"), dict) else {},
        ):
            for key in ("class", "className", "class_name", "classes"):
                value = source.get(key)
                if value:
                    raw_values.append(value)
        raw_values.extend(cls.assigned_group_classes(spec, flow_data if isinstance(flow_data, dict) else {}))
        names = []
        for value in raw_values:
            names.extend(cls.split_class_value(value))
        return [name for name in names if name]

    @classmethod
    def assigned_group_classes(cls, spec, flow_data):
        if not isinstance(flow_data, dict):
            return []
        keys = cls.group_assignment_keys(spec)
        values = []
        for key in (
            "groupClassAssignments",
            "group_class_assignments",
            "subgraphClassAssignments",
            "subgraph_class_assignments",
            "clusterClassAssignments",
            "cluster_class_assignments",
            "groupClasses",
            "group_classes",
            "subgraphClasses",
            "subgraph_classes",
        ):
            values.extend(cls.assigned_group_classes_from_value(keys, flow_data.get(key)))
        return values

    @classmethod
    def assigned_group_classes_from_value(cls, keys, assignments):
        if isinstance(assignments, dict):
            values = []
            for key in keys:
                if key in assignments:
                    values.append(assignments.get(key))
            for class_name, targets in assignments.items():
                if class_name in keys:
                    continue
                if any(target in keys for target in cls.split_class_value(targets)):
                    values.append(class_name)
            return values
        if isinstance(assignments, list):
            values = []
            for item in assignments:
                if isinstance(item, dict):
                    class_value = item.get("class") or item.get("className") or item.get("class_name") or item.get("classes")
                    target_value = item.get("groups") or item.get("subgraphs") or item.get("clusters") or item.get("targets") or item.get("ids")
                    if any(target in keys for target in cls.split_class_value(target_value)):
                        values.append(class_value)
                elif isinstance(item, str):
                    parts = item.replace(",", " ").split()
                    if len(parts) >= 2 and any(target in keys for target in parts[:-1]):
                        values.append(parts[-1])
            return values
        return []

    @staticmethod
    def group_assignment_keys(spec):
        keys = []
        for key in ("id", "label", "title", "name"):
            value = spec.get(key)
            if value not in (None, ""):
                keys.append(str(value))
        return keys

    @staticmethod
    def split_class_value(value):
        return split_class_value(value)

    @staticmethod
    def group_label_for_node(wrapper):
        raw_node = getattr(getattr(wrapper, "node", None), "data", None)
        if not isinstance(raw_node, dict):
            return ""
        visual = raw_node.get("visual") if isinstance(raw_node.get("visual"), dict) else {}
        for source in (visual, raw_node):
            for key in ("group", "subgraph", "cluster", "section", "phase"):
                value = source.get(key)
                if value:
                    return str(value)
            level = source.get("level")
            if level not in (None, ""):
                return f"Level {level}"
        return ""

    @staticmethod
    def flow_dict(flow_data):
        return flow_data.data if flow_data and hasattr(flow_data, "data") else {}

    @staticmethod
    def param_bool(value, default=False):
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            text = value.strip().lower()
            if text in {"1", "true", "yes", "y", "on"}:
                return True
            if text in {"0", "false", "no", "n", "off", ""}:
                return False
        return bool(value)
