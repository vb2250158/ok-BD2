import json
import threading
from types import SimpleNamespace

from ok.gui.Communicate import communicate
from ok.task.behavior_tree import (
    BehaviorTreeRegistry,
    BehaviorTreeRunner,
    BehaviorTreeStatus,
)
from ok.task.flow_chart import FlowChartLoader, FlowChartRunner, FlowChartTask
from ok.task.visual_flow_types import FLOW_TYPE_FLOW_CHART, VISUAL_FLOW_TYPE_KEY
from ok.task.visual_flow_runtime import VISUAL_FLOW_PATH_KEY, VISUAL_FLOW_STACK_KEY, VISUAL_FLOW_UID_KEY


class DummyExecutor:
    def __init__(self):
        self.onetime_tasks = []
        self.trigger_tasks = []
        self.exit_event = threading.Event()
        self.feature_set = None
        self.interaction = SimpleNamespace(on_run=lambda: None)
        self.scene = None


class DummyApp:
    headless = True

    def tr(self, message):
        return message


class DummyTask:
    def __init__(self):
        self.info = {}
        self.slept = []

    def info_set(self, key, value):
        self.info[key] = value

    def sleep(self, seconds):
        self.slept.append(seconds)


def flow_chart(nodes, edges=None, name="flow"):
    return {
        "schemaVersion": 1,
        VISUAL_FLOW_TYPE_KEY: FLOW_TYPE_FLOW_CHART,
        "uid": name,
        "name": name,
        "nodes": nodes,
        "edges": edges or [],
    }


def test_flow_chart_runner_runs_action_sequence():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("first", lambda context, params: calls.append("first") or True)
    registry.register_action("second", lambda context, params: calls.append("second") or True)
    flow = flow_chart(
        [
            {"uid": "first", "type": "action", "name": "first", "params": {"action": "first"}},
            {"uid": "second", "type": "action", "name": "second", "params": {"action": "second"}},
        ],
        [{"from": "first", "to": "second"}],
    )

    status = FlowChartRunner(DummyTask(), flow, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["first", "second"]


def test_flow_chart_runtime_event_exposes_visual_flow_fields():
    registry = BehaviorTreeRegistry()
    registry.register_action("pass", lambda context, params: True)
    flow = flow_chart([
        {"uid": "node", "type": "action", "name": "node", "params": {"action": "pass"}}
    ], name="flow")
    events = []

    def capture(_task, event):
        events.append(event)

    communicate.behavior_tree_node_status.connect(capture)
    try:
        status = FlowChartRunner(DummyTask(), flow, registry, current_flow_path="flow.json").run()
    finally:
        communicate.behavior_tree_node_status.disconnect(capture)

    assert status == BehaviorTreeStatus.SUCCESS
    assert events[-1][VISUAL_FLOW_TYPE_KEY] == FLOW_TYPE_FLOW_CHART
    assert events[-1][VISUAL_FLOW_UID_KEY] == "flow"
    assert events[-1][VISUAL_FLOW_PATH_KEY] == "flow.json"
    assert events[-1]["tree_uid"] == "flow"
    assert events[-1]["tree_path"] == "flow.json"
    assert events[-1][VISUAL_FLOW_STACK_KEY][-1][VISUAL_FLOW_UID_KEY] == "flow"


def test_flow_chart_runner_supports_start_and_end_nodes():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("main", lambda context, params: calls.append("main") or True)
    flow = flow_chart(
        [
            {"uid": "start", "type": "start", "name": "Start"},
            {"uid": "main", "type": "action", "name": "Main", "params": {"action": "main"}},
            {"uid": "end", "type": "end", "name": "End"},
        ],
        [
            {"from": "start", "to": "main"},
            {"from": "main", "to": "end"},
        ],
    )

    status = FlowChartRunner(DummyTask(), flow, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["main"]


def test_flow_chart_runner_stops_path_at_end_node():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("after", lambda context, params: calls.append("after") or True)
    flow = flow_chart(
        [
            {"uid": "start", "type": "start", "name": "Start"},
            {"uid": "end", "type": "end", "name": "End"},
            {"uid": "after", "type": "action", "name": "After", "params": {"action": "after"}},
        ],
        [
            {"from": "start", "to": "end"},
            {"from": "end", "to": "after"},
        ],
    )

    status = FlowChartRunner(DummyTask(), flow, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == []


def test_flow_chart_runner_continues_after_failed_node_when_edge_exists():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("try_delete", lambda context, params: calls.append("try_delete") and False)
    registry.register_action("resume", lambda context, params: calls.append("resume") or True)
    flow = flow_chart(
        [
            {"uid": "delete-save", "type": "action", "name": "delete", "params": {"action": "try_delete"}},
            {"uid": "resume", "type": "action", "name": "resume", "params": {"action": "resume"}},
        ],
        [{"from": "delete-save", "to": "resume"}],
    )

    status = FlowChartRunner(DummyTask(), flow, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["try_delete", "resume"]


def test_flow_chart_runner_keeps_leaf_failure_as_flow_failure():
    registry = BehaviorTreeRegistry()
    registry.register_action("fail", lambda context, params: False)
    flow = flow_chart([
        {"uid": "leaf", "type": "action", "name": "leaf", "params": {"action": "fail"}},
    ])

    status = FlowChartRunner(DummyTask(), flow, registry).run()

    assert status == BehaviorTreeStatus.FAILURE


def test_flow_chart_runner_allows_bounded_choice_loop():
    registry = BehaviorTreeRegistry()
    state = {"remaining": 2}
    calls = []
    registry.register_condition("has_work", lambda context, params: state["remaining"] > 0)

    def clear_once(context, params):
        calls.append("clear")
        state["remaining"] -= 1
        return True

    registry.register_action("clear_once", clear_once)
    flow = flow_chart(
        [
            {
                "uid": "choice",
                "type": "flow_choice",
                "name": "choice",
                "branches": [
                    {"condition": "has_work", "to": "clear"},
                    {"to": "done"},
                ],
            },
            {"uid": "clear", "type": "action", "name": "clear", "params": {"action": "clear_once"}},
            {"uid": "done", "type": "wait", "name": "done", "params": {"seconds": 0.1}},
        ],
        [
            {"from": "choice", "to": "clear"},
            {"from": "choice", "to": "done"},
            {"from": "clear", "to": "choice"},
        ],
    )
    registry.register_action("wait", lambda context, params: True)

    status = FlowChartRunner(DummyTask(), flow, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["clear", "clear"]


def test_flow_chart_choice_can_stop_when_current_level_reaches_target():
    task = DummyTask()
    task.info["Current Level"] = "Lv. 30"
    flow = flow_chart(
        [
            {
                "uid": "guard",
                "type": "flow_choice",
                "name": "level guard",
                "branches": [
                    {"condition": "level_reached", "target_level": 30, "to": "done"},
                    {"to": "run-current-level"},
                ],
            },
            {"uid": "run-current-level", "type": "wait", "name": "run", "params": {"seconds": 1}},
            {"uid": "done", "type": "wait", "name": "done", "params": {"seconds": 0}},
        ],
        [
            {"from": "guard", "to": "done"},
            {"from": "guard", "to": "run-current-level"},
        ],
    )

    status = FlowChartRunner(task, flow).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert task.info["Current Level"] == 30
    assert task.info["Target Level"] == 30
    assert task.slept == [0]


def test_flow_chart_runner_runs_runtime_guards_before_action():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("guard", lambda context, params: calls.append("guard") or True)
    registry.register_action("main", lambda context, params: calls.append("main") or True)
    guard_flow = flow_chart([
        {"uid": "guard-action", "type": "action", "name": "guard", "params": {"action": "guard"}}
    ], name="guard")
    parent = flow_chart([
        {"uid": "main-action", "type": "action", "name": "main", "params": {"action": "main"}}
    ], name="parent")
    parent["metadata"] = {"runtimeGuards": [{"flow_path": "guard.json"}]}
    guard_task = SimpleNamespace(flow_path="guard.json", name="guard", flow_data=guard_flow)

    status = FlowChartRunner(
        DummyTask(),
        parent,
        registry,
        flow_chart_resolver=lambda flow_path: guard_task if flow_path == "guard.json" else None,
    ).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["guard", "main"]


def test_flow_chart_runner_runs_runtime_guards_before_choice():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("guard", lambda context, params: calls.append("guard") or True)
    registry.register_action("main", lambda context, params: calls.append("main") or True)
    guard_flow = flow_chart([
        {"uid": "guard-action", "type": "action", "name": "guard", "params": {"action": "guard"}}
    ], name="guard")
    parent = flow_chart([
        {
            "uid": "choice",
            "type": "flow_choice",
            "name": "choice",
            "branches": [{"to": "main-action"}],
        },
        {"uid": "main-action", "type": "action", "name": "main", "params": {"action": "main"}},
    ], [{"from": "choice", "to": "main-action"}], name="parent")
    parent["metadata"] = {"runtimeGuards": [{"flow_path": "guard.json", "runBefore": ["flow_choice"]}]}
    guard_task = SimpleNamespace(flow_path="guard.json", name="guard", flow_data=guard_flow)

    status = FlowChartRunner(
        DummyTask(),
        parent,
        registry,
        flow_chart_resolver=lambda flow_path: guard_task if flow_path == "guard.json" else None,
    ).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["guard", "main"]


def test_flow_chart_runtime_guard_run_before_filters_node_types():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("guard", lambda context, params: calls.append("guard") or True)
    registry.register_action("main", lambda context, params: calls.append("main") or True)
    guard_flow = flow_chart([
        {"uid": "guard-action", "type": "action", "name": "guard", "params": {"action": "guard"}}
    ], name="guard")
    parent = flow_chart([
        {"uid": "main-action", "type": "action", "name": "main", "params": {"action": "main"}},
    ], name="parent")
    parent["metadata"] = {"runtimeGuards": [{"flow_path": "guard.json", "runBefore": ["flow_choice"]}]}
    guard_task = SimpleNamespace(flow_path="guard.json", name="guard", flow_data=guard_flow)

    status = FlowChartRunner(
        DummyTask(),
        parent,
        registry,
        flow_chart_resolver=lambda flow_path: guard_task if flow_path == "guard.json" else None,
    ).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["main"]


def test_flow_chart_runner_runs_behavior_subtree():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("child", lambda context, params: calls.append("child") or True)
    child_tree = {
        "schemaVersion": 1,
        "uid": "child-tree",
        "name": "child",
        "root": {
            "uid": "child-action",
            "type": "action",
            "name": "child action",
            "params": {"action": "child"},
        },
    }
    flow = flow_chart([
        {
            "uid": "run-child",
            "type": "run_behavior_tree",
            "name": "run child",
            "params": {"tree_path": "child.json"},
        }
    ])
    child_task = SimpleNamespace(tree_path="child.json", name="child", tree_data=child_tree)

    status = FlowChartRunner(
        DummyTask(),
        flow,
        registry,
        behavior_tree_resolver=lambda tree_path: child_task if tree_path == "child.json" else None,
    ).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["child"]


def test_flow_chart_runner_runs_subflow():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("sub", lambda context, params: calls.append("sub") or True)
    subflow = flow_chart([
        {"uid": "sub-action", "type": "action", "name": "sub", "params": {"action": "sub"}}
    ], name="subflow")
    parent = flow_chart([
        {
            "uid": "run-subflow",
            "type": "run_flow_chart",
            "name": "run subflow",
            "params": {"flow_path": "subflow.json"},
        }
    ], name="parent")
    subflow_task = SimpleNamespace(flow_path="subflow.json", name="subflow", flow_data=subflow)

    status = FlowChartRunner(
        DummyTask(),
        parent,
        registry,
        flow_chart_resolver=lambda flow_path: subflow_task if flow_path == "subflow.json" else None,
    ).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["sub"]


def test_behavior_tree_runner_runs_flow_chart():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("flow", lambda context, params: calls.append("flow") or True)
    flow = flow_chart([
        {"uid": "flow-action", "type": "action", "name": "flow", "params": {"action": "flow"}}
    ])
    flow_task = SimpleNamespace(flow_path="flow.json", name="flow", flow_data=flow)
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "tree",
        "root": {
            "uid": "run-flow",
            "type": "run_flow_chart",
            "name": "run flow",
            "params": {"flow_path": "flow.json"},
        },
    }

    status = BehaviorTreeRunner(
        DummyTask(),
        tree,
        registry,
        flow_chart_resolver=lambda flow_path: flow_task if flow_path == "flow.json" else None,
    ).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["flow"]


def test_flow_chart_loader_loads_visible_task(tmp_path):
    registry = BehaviorTreeRegistry()
    path = tmp_path / "flow.json"
    path.write_text(json.dumps(flow_chart([
        {"uid": "node", "type": "action", "name": "node", "params": {"action": "noop"}}
    ]), ensure_ascii=False), encoding="utf-8")
    loader = FlowChartLoader(DummyExecutor(), DummyApp(), flow_folder=str(tmp_path), registry=registry)

    tasks = loader.refresh(emit=False)

    assert len(tasks) == 1
    assert loader.task_by_path("flow.json") is tasks[0]


def test_flow_chart_task_config_toggles_node_enabled_and_writes_json(tmp_path):
    path = tmp_path / "flow.json"
    data = flow_chart([
        {
            "uid": "delete-save",
            "type": "action",
            "name": "delete",
            "params": {"action": "noop"},
            "enabled": False,
        }
    ])
    data["metadata"] = {
        "configOptions": [
            {"key": "删除存档", "default": False, "node_uid": "delete-save", "description": "delete save"},
            {"key": "跳过剧情", "default": True, "description": "skip story"},
        ]
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    task = FlowChartTask(str(path), data, executor=DummyExecutor(), app=DummyApp())
    task.after_init(executor=DummyExecutor())

    assert task.config["删除存档"] is False
    assert task.config["跳过剧情"] is True

    task.config["删除存档"] = True
    saved = json.loads(path.read_text(encoding="utf-8"))

    assert saved["metadata"]["configValues"]["删除存档"] is True
    assert "enabled" not in saved["nodes"][0]


def test_flow_chart_choice_can_branch_on_task_config():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("skip", lambda context, params: calls.append("skip") or True)
    registry.register_action("tap", lambda context, params: calls.append("tap") or True)
    flow = flow_chart(
        [
            {
                "uid": "choice",
                "type": "flow_choice",
                "name": "mode",
                "branches": [
                    {"condition": "flow_config_enabled", "key": "跳过剧情", "default": True, "to": "skip"},
                    {"to": "tap"},
                ],
            },
            {"uid": "skip", "type": "action", "name": "skip", "params": {"action": "skip"}},
            {"uid": "tap", "type": "action", "name": "tap", "params": {"action": "tap"}},
        ],
        [
            {"from": "choice", "to": "skip"},
            {"from": "choice", "to": "tap"},
        ],
    )
    task = DummyTask()
    task.config = {"跳过剧情": False}

    status = FlowChartRunner(task, flow, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["tap"]
