import pytest

from ok.gui.visual_flow.flow_layout import FlowLayoutConfig, LayeredFlowLayout


class LayoutNode:
    def __init__(self, uid, outgoing=None, minlens=None, visual=None):
        self.uid = uid
        self._outgoing = list(outgoing or [])
        self._minlens = dict(minlens or {})
        self.node = type("NodePayload", (), {"data": {"visual": dict(visual or {})}})()

    def outgoing_uids(self):
        return list(self._outgoing)

    def edge_minlen(self, target_uid):
        return self._minlens.get(target_uid, 1)


def layout_for(nodes, direction="TD"):
    return LayeredFlowLayout(FlowLayoutConfig(
        node_width=100,
        node_height=50,
        rank_gap=40,
        node_gap=20,
        direction=direction,
    )).layout(nodes)


def layout_for_flow(nodes, flow_data, direction="TD"):
    return LayeredFlowLayout(FlowLayoutConfig(
        node_width=100,
        node_height=50,
        rank_gap=40,
        node_gap=20,
        direction=direction,
    ), flow_data).layout(nodes)


def test_layered_flow_layout_places_successors_in_later_ranks():
    positions = layout_for([
        LayoutNode("start", ["middle"]),
        LayoutNode("middle", ["end"]),
        LayoutNode("end"),
    ])

    assert positions["middle"][1] > positions["start"][1]
    assert positions["end"][1] > positions["middle"][1]
    assert positions["start"][0] == positions["middle"][0] == positions["end"][0]


def test_layered_flow_layout_stacks_parallel_successors():
    positions = layout_for([
        LayoutNode("start", ["left", "right"]),
        LayoutNode("left"),
        LayoutNode("right"),
    ])

    assert positions["left"][1] == positions["right"][1]
    assert positions["right"][0] >= positions["left"][0] + 120


def test_layered_flow_layout_centers_narrow_layers_over_wide_layers():
    positions = layout_for([
        LayoutNode("start", ["left", "middle", "right"]),
        LayoutNode("left"),
        LayoutNode("middle"),
        LayoutNode("right"),
    ])

    branch_center = (positions["left"][0] + positions["right"][0]) / 2
    assert positions["start"][0] == branch_center


def test_layered_flow_layout_handles_cycles_from_first_node():
    positions = layout_for([
        LayoutNode("choice", ["work", "done"]),
        LayoutNode("work", ["choice"]),
        LayoutNode("done"),
    ])

    assert set(positions) == {"choice", "work", "done"}
    assert positions["choice"][1] == 40.0
    assert positions["work"][1] > positions["choice"][1]
    assert positions["done"][1] > positions["choice"][1]


def test_layered_flow_layout_respects_edge_minlen_rank_span():
    positions = layout_for([
        LayoutNode("start", ["near", "far"], {"far": 3}),
        LayoutNode("near"),
        LayoutNode("far"),
    ])

    row_step = 50 + 40
    assert positions["near"][1] == positions["start"][1] + row_step
    assert positions["far"][1] == positions["start"][1] + row_step * 3


def test_layered_flow_layout_supports_mermaid_lr_direction():
    positions = layout_for([
        LayoutNode("start", ["middle"]),
        LayoutNode("middle", ["end"]),
        LayoutNode("end"),
    ], direction="LR")

    assert positions["middle"][0] > positions["start"][0]
    assert positions["end"][0] > positions["middle"][0]
    assert positions["start"][1] == positions["middle"][1] == positions["end"][1]


def test_layered_flow_layout_supports_mermaid_rl_direction():
    positions = layout_for([
        LayoutNode("start", ["middle"]),
        LayoutNode("middle", ["end"]),
        LayoutNode("end"),
    ], direction="RL")

    assert positions["middle"][0] < positions["start"][0]
    assert positions["end"][0] < positions["middle"][0]
    assert positions["start"][1] == positions["middle"][1] == positions["end"][1]


def test_layered_flow_layout_supports_mermaid_bt_direction():
    positions = layout_for([
        LayoutNode("start", ["middle"]),
        LayoutNode("middle", ["end"]),
        LayoutNode("end"),
    ], direction="BT")

    assert positions["middle"][1] < positions["start"][1]
    assert positions["end"][1] < positions["middle"][1]
    assert positions["start"][0] == positions["middle"][0] == positions["end"][0]


@pytest.mark.parametrize("direction", ["TB", "top-bottom", "top_to_bottom", "top down"])
def test_layered_flow_layout_supports_mermaid_top_down_direction_aliases(direction):
    positions = layout_for([
        LayoutNode("start", ["middle"]),
        LayoutNode("middle", ["end"]),
        LayoutNode("end"),
    ], direction=direction)

    assert positions["middle"][1] > positions["start"][1]
    assert positions["end"][1] > positions["middle"][1]
    assert positions["start"][0] == positions["middle"][0] == positions["end"][0]


@pytest.mark.parametrize("direction", ["right-left", "right_to_left", "right left"])
def test_layered_flow_layout_supports_mermaid_right_left_direction_aliases(direction):
    positions = layout_for([
        LayoutNode("start", ["middle"]),
        LayoutNode("middle", ["end"]),
        LayoutNode("end"),
    ], direction=direction)

    assert positions["middle"][0] < positions["start"][0]
    assert positions["end"][0] < positions["middle"][0]
    assert positions["start"][1] == positions["middle"][1] == positions["end"][1]


def test_layered_flow_layout_supports_data_driven_rank_hints():
    positions = layout_for([
        LayoutNode("start", ["near", "later"]),
        LayoutNode("near"),
        LayoutNode("later", visual={"rank": 3}),
    ])

    row_step = 50 + 40
    assert positions["near"][1] == positions["start"][1] + row_step
    assert positions["later"][1] == positions["start"][1] + row_step * 3


def test_layered_flow_layout_supports_data_driven_order_hints():
    positions = layout_for([
        LayoutNode("start", ["left", "right"]),
        LayoutNode("left", visual={"order": 2}),
        LayoutNode("right", visual={"order": 1}),
    ])

    assert positions["right"][0] < positions["left"][0]


def test_layered_flow_layout_supports_flow_level_rank_and_order_hints():
    positions = layout_for_flow([
        LayoutNode("start", ["left", "right", "later"]),
        LayoutNode("left"),
        LayoutNode("right"),
        LayoutNode("later"),
    ], {
        "layout": {
            "sameRank": [["left", "right"]],
            "nodeRanks": {"later": 3},
            "nodeOrders": {"right": 1, "left": 2},
        }
    })

    row_step = 50 + 40
    assert positions["right"][0] < positions["left"][0]
    assert positions["right"][1] == positions["left"][1]
    assert positions["later"][1] == positions["start"][1] + row_step * 3


def test_layered_flow_layout_supports_explicit_rank_groups():
    positions = layout_for_flow([
        LayoutNode("start", ["prepare", "review"]),
        LayoutNode("prepare"),
        LayoutNode("review"),
    ], {
        "rankGroups": [
            {"rank": 2, "nodes": ["prepare", "review"]},
        ],
        "orders": {"review": 1, "prepare": 2},
    })

    row_step = 50 + 40
    assert positions["prepare"][1] == positions["start"][1] + row_step * 2
    assert positions["review"][1] == positions["prepare"][1]
    assert positions["review"][0] < positions["prepare"][0]
