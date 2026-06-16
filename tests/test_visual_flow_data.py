import json

from ok.gui.visual_flow.flow_data import (
    BehaviorTreeFlowData,
    FlowChartFlowData,
)
from ok.task.visual_flow_types import (
    FLOW_TYPE_BEHAVIOR_TREE,
    FLOW_TYPE_FLOW_CHART,
    VISUAL_FLOW_TYPE_KEY,
)
from ok.gui.visual_flow.node_data import (
    BehaviorTreeControlNodeData,
    FlowChartChoiceNodeData,
    SharedActionNodeData,
    SharedConditionNodeData,
)
from ok.task.behavior_tree import VISIBLE_IN_TASK_LIST_KEY


def test_visual_flow_data_exposes_root_steps_and_updates_nodes(tmp_path):
    path = tmp_path / "flow.json"
    path.write_text(json.dumps({
        "schemaVersion": 1,
        "uid": "flow",
        "name": "流程",
        "description": "说明",
        VISIBLE_IN_TASK_LIST_KEY: True,
        "root": {
            "uid": "root",
            "type": "sequence",
            "name": "根",
            "children": [
                {
                    "uid": "close",
                    "type": "subtree",
                    "name": "关闭公告",
                    "params": {"tree_path": "close_announcement.json"},
                }
            ],
        },
    }, ensure_ascii=False), encoding="utf-8")

    flow = BehaviorTreeFlowData.load(path)

    assert flow.visual_flow_type == FLOW_TYPE_BEHAVIOR_TREE
    assert flow.name == "流程"
    assert [step.uid for step in flow.root_steps] == ["close"]
    assert flow.default_selected_uid() == "close"
    assert flow.projection_note.startswith("这是行为树数据")
    assert flow.wrapper("root").outgoing_uids() == ["close"]
    assert isinstance(flow.node("root"), BehaviorTreeControlNodeData)

    flow.name = "新流程"
    flow.visible_in_task_list = False
    flow.set_node_name("close", "关闭前置公告")
    flow.set_node_enabled("close", False)
    flow.save()

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved[VISUAL_FLOW_TYPE_KEY] == FLOW_TYPE_BEHAVIOR_TREE
    assert saved["name"] == "新流程"
    assert saved[VISIBLE_IN_TASK_LIST_KEY] is False
    assert saved["root"]["children"][0]["name"] == "关闭前置公告"
    assert saved["root"]["children"][0]["enabled"] is False


def test_flow_chart_data_uses_nodes_and_edges(tmp_path):
    path = tmp_path / "flow_chart.json"
    path.write_text(json.dumps({
        "schemaVersion": 1,
        "visualFlowType": FLOW_TYPE_FLOW_CHART,
        "uid": "flow-chart",
        "name": "流程图",
        "description": "说明",
        "nodes": [
            {
                "uid": "start",
                "type": "action",
                "name": "开始",
                "params": {"action": "click_template"},
            },
            {
                "uid": "choice",
                "type": "flow_choice",
                "name": "流程图选择",
                "branches": [
                    {
                        "condition": "template_visible",
                        "to": "end",
                    }
                ],
            },
            {
                "uid": "end",
                "type": "condition",
                "name": "结束条件",
                "params": {"condition": "template_visible"},
            },
        ],
        "edges": [{"from": "start", "to": "choice"}, {"from": "choice", "to": "end"}],
    }, ensure_ascii=False), encoding="utf-8")

    flow = FlowChartFlowData.load(path)

    assert flow.visual_flow_type == FLOW_TYPE_FLOW_CHART
    assert [step.uid for step in flow.root_steps] == ["start"]
    assert flow.wrapper("start").outgoing_uids() == ["choice"]
    assert flow.node("end").node_type == "condition"
    assert isinstance(flow.node("start"), SharedActionNodeData)
    assert isinstance(flow.node("choice"), FlowChartChoiceNodeData)
    assert isinstance(flow.node("end"), SharedConditionNodeData)

    flow.set_node_enabled("end", False)
    flow.save()

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["nodes"][2]["enabled"] is False
