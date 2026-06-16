from ok.task.visual_flow_types import FLOW_TYPE_BEHAVIOR_TREE, FLOW_TYPE_FLOW_CHART


class NodeData:
    """Common visual node payload."""

    def __init__(self, data):
        self.data = data

    @property
    def uid(self):
        return self.data.get("uid")

    @property
    def name(self):
        return self.data.get("name", "")

    @name.setter
    def name(self, value):
        self.data["name"] = value

    @property
    def node_type(self):
        return self.data.get("type", "")

    @property
    def params(self):
        return self.data.get("params") or {}

    @property
    def enabled(self):
        return bool(self.data.get("enabled", True))

    @enabled.setter
    def enabled(self, value):
        if value:
            self.data.pop("enabled", None)
        else:
            self.data["enabled"] = False

    def get(self, key, default=None):
        return self.data.get(key, default)

    def to_dict(self):
        return self.data


class SharedActionNodeData(NodeData):
    """Action node data shared by behavior trees and flow charts."""

    @property
    def action_name(self):
        return self.params.get("action") or self.params.get("name") or ""


class SharedConditionNodeData(NodeData):
    """Condition node data shared by behavior trees and flow charts."""

    @property
    def condition_name(self):
        return self.params.get("condition") or self.params.get("name") or ""


class BehaviorTreeControlNodeData(NodeData):
    """Behavior-tree-only control node data, such as sequence and selector."""

    @property
    def children(self):
        return self.data.get("children") or []


class FlowChartChoiceNodeData(NodeData):
    """Flow-chart-only choice node data."""

    @property
    def branches(self):
        return self.data.get("branches") or []


class GenericNodeData(NodeData):
    """Fallback node data for nodes that do not yet need specialized behavior."""


def create_node_data(raw_node, flow_type):
    node_type = raw_node.get("type", "")
    if node_type == "action":
        return SharedActionNodeData(raw_node)
    if node_type == "condition":
        return SharedConditionNodeData(raw_node)
    if flow_type == FLOW_TYPE_BEHAVIOR_TREE and node_type in {"sequence", "selector"}:
        return BehaviorTreeControlNodeData(raw_node)
    if flow_type == FLOW_TYPE_FLOW_CHART and node_type == "flow_choice":
        return FlowChartChoiceNodeData(raw_node)
    return GenericNodeData(raw_node)
