from ok.gui.visual_flow.flow_data import (
    BehaviorTreeFlowData,
    FlowChartFlowData,
    VisualFlowData,
)
from ok.gui.visual_flow.node_data import (
    BehaviorTreeControlNodeData,
    FlowChartChoiceNodeData,
    GenericNodeData,
    NodeData,
    SharedActionNodeData,
    SharedConditionNodeData,
)
from ok.gui.visual_flow.node_wrappers import BehaviorTreeNodeWrapper, FlowChartNodeWrapper, NodeWrapper
from ok.gui.visual_flow.visual_flow_editor_tab import VisualFlowEditorTab

__all__ = [
    "BehaviorTreeFlowData",
    "BehaviorTreeControlNodeData",
    "BehaviorTreeNodeWrapper",
    "FlowChartFlowData",
    "FlowChartChoiceNodeData",
    "FlowChartNodeWrapper",
    "GenericNodeData",
    "NodeData",
    "NodeWrapper",
    "SharedActionNodeData",
    "SharedConditionNodeData",
    "VisualFlowEditorTab",
    "VisualFlowData",
    "VisualFlowTab",
]


def __getattr__(name):
    if name == "VisualFlowTab":
        from ok.gui.visual_flow.visual_flow_tab import VisualFlowTab
        return VisualFlowTab
    raise AttributeError(name)
