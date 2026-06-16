import json

from ok.task.behavior_tree import VISIBLE_IN_TASK_LIST_KEY, validate_behavior_tree
from ok.task.visual_flow_types import (
    FLOW_TYPE_BEHAVIOR_TREE,
    FLOW_TYPE_FLOW_CHART,
    VISUAL_FLOW_TYPE_KEY,
)
from ok.gui.visual_flow.node_data import create_node_data
from ok.gui.visual_flow.node_wrappers import BehaviorTreeNodeWrapper, FlowChartNodeWrapper, NodeWrapper


class VisualFlowData:
    """Base JSON-backed data model for visual flow views."""

    flow_type = ""
    wrapper_class = NodeWrapper

    def __init__(self, path=None, data=None):
        self.path = path
        self.data = data or {}
        self.ensure_flow_type()
        self.node_by_uid = {}
        self.wrapper_by_uid = {}
        self.rebuild_index()

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8") as f:
            return cls(path, json.load(f))

    @property
    def name(self):
        return self.data.get("name", "")

    @name.setter
    def name(self, value):
        self.data["name"] = value

    @property
    def description(self):
        return self.data.get("description", "")

    @description.setter
    def description(self, value):
        self.data["description"] = value

    @property
    def visible_in_task_list(self):
        return bool(self.data.get(VISIBLE_IN_TASK_LIST_KEY, True))

    @visible_in_task_list.setter
    def visible_in_task_list(self, value):
        self.data[VISIBLE_IN_TASK_LIST_KEY] = bool(value)

    @property
    def root(self):
        return self.data.get("root") or {}

    @property
    def root_steps(self):
        if not self.root:
            return []
        root_wrapper = self.wrapper_for_raw_node(self.root)
        if not root_wrapper:
            return []
        return root_wrapper.children() or [root_wrapper]

    @property
    def visual_flow_type(self):
        return self.data.get(VISUAL_FLOW_TYPE_KEY) or self.flow_type

    def ensure_flow_type(self):
        if self.flow_type and not self.data.get(VISUAL_FLOW_TYPE_KEY):
            self.data[VISUAL_FLOW_TYPE_KEY] = self.flow_type

    def default_selected_uid(self):
        steps = self.root_steps
        if not steps:
            return None
        return steps[0].uid

    def node(self, uid):
        return self.node_by_uid.get(uid)

    def wrapper(self, uid):
        return self.wrapper_by_uid.get(uid)

    def set_node_name(self, uid, name):
        node = self.node(uid)
        if node is not None:
            node.name = name

    def set_node_enabled(self, uid, enabled):
        node = self.node(uid)
        if node is None:
            return
        node.enabled = enabled

    def rebuild_index(self):
        self.node_by_uid = {}
        self.wrapper_by_uid = {}
        self._collect_nodes(self.root)

    def validate(self, registry=None):
        validate_behavior_tree(self.data, registry)

    def save(self, registry=None):
        self.validate(registry)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
            f.write("\n")

    def _collect_nodes(self, node):
        if not isinstance(node, dict):
            return
        self._add_raw_node(node)
        for child in node.get("children") or []:
            self._collect_nodes(child)

    def _add_raw_node(self, raw_node):
        node_data = create_node_data(raw_node, self.flow_type)
        wrapper = self.wrapper_class(self, node_data)
        self.node_by_uid[node_data.uid] = node_data
        self.wrapper_by_uid[node_data.uid] = wrapper
        return wrapper

    def wrapper_for_raw_node(self, raw_node):
        uid = raw_node.get("uid") if isinstance(raw_node, dict) else None
        if not uid:
            return None
        wrapper = self.wrapper_by_uid.get(uid)
        if wrapper:
            return wrapper
        return self._add_raw_node(raw_node)


class BehaviorTreeFlowData(VisualFlowData):
    """Behavior-tree visual flow data."""

    flow_type = FLOW_TYPE_BEHAVIOR_TREE
    wrapper_class = BehaviorTreeNodeWrapper

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8") as f:
            return cls(path, json.load(f))

    @property
    def projection_note(self):
        return "这是行为树数据；请在行为树页编辑，不和流程图数据互转。"

    def hidden_detail_count(self):
        root_child_uids = {wrapper.uid for wrapper in self.root_steps}
        return sum(
            1
            for uid, node in self.node_by_uid.items()
            if uid not in root_child_uids and node.data is not self.root
        )


class FlowChartFlowData(VisualFlowData):
    """Flow-chart visual flow data.

    Flow charts use their own node and edge lists. They may reference the same
    task templates conceptually, but they are not persisted as behavior trees.
    """

    flow_type = FLOW_TYPE_FLOW_CHART
    wrapper_class = FlowChartNodeWrapper

    @property
    def nodes(self):
        return list(self.data.get("nodes") or [])

    @property
    def edges(self):
        return list(self.data.get("edges") or [])

    @property
    def root_steps(self):
        incoming = {edge.get("to") for edge in self.edges if edge.get("to")}
        starts = [self.wrapper(node.get("uid")) for node in self.nodes if node.get("uid") not in incoming]
        starts = [wrapper for wrapper in starts if wrapper]
        if starts:
            return starts
        return [self.wrapper(node.get("uid")) for node in self.nodes if self.wrapper(node.get("uid"))]

    @property
    def projection_note(self):
        return "这是流程图数据；不会自动转换或覆盖行为树。"

    def validate(self, registry=None):
        if self.visual_flow_type != FLOW_TYPE_FLOW_CHART:
            raise ValueError(f"Expected {FLOW_TYPE_FLOW_CHART}, got {self.visual_flow_type}")
        if not isinstance(self.data.get("nodes"), list):
            raise ValueError("Flow chart requires nodes list")
        if not isinstance(self.data.get("edges", []), list):
            raise ValueError("Flow chart edges must be a list")

    def _collect_nodes(self, node):
        for flow_node in self.nodes:
            if isinstance(flow_node, dict):
                self._add_raw_node(flow_node)
