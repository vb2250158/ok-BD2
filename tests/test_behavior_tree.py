import json
import os
import sys
import threading
from types import SimpleNamespace

import pytest

from ok.task.behavior_tree import (
    BehaviorTreeParamSpec,
    BehaviorTreeLoader,
    BehaviorTreeRegistry,
    BehaviorTreeRunner,
    BehaviorTreeStatus,
    BehaviorTreeTask,
    BehaviorTreeValidationError,
    behavior_tree_node_type_specs,
    behavior_tree_supported_node_types,
    create_default_behavior_tree,
    register_behavior_tree_extensions,
    validate_behavior_tree,
)


class DummyExecutor:
    def __init__(self):
        self.onetime_tasks = []
        self.trigger_tasks = []
        self.exit_event = threading.Event()
        self.feature_set = None
        self.interaction = DummyInteraction()
        self.scene = None

    def remove_onetime_task(self, task):
        if task in self.onetime_tasks:
            self.onetime_tasks.remove(task)
            return True
        return False

    def sleep(self, timeout):
        return None

    def reset_scene(self, check_enabled=True):
        return None


class DummyInteraction:
    def on_run(self):
        return None


class DummyApp:
    headless = True

    def tr(self, message):
        return message


class DummyTask:
    def __init__(self):
        self.info = {}
        self.slept = []
        self.shots = []

    def info_set(self, key, value):
        self.info[key] = value

    def sleep(self, seconds):
        self.slept.append(seconds)

    def screenshot(self, name, show_box=False):
        self.shots.append((name, show_box))


class TemplateTask(DummyTask):
    def __init__(self):
        super().__init__()
        self.executor = SimpleNamespace(feature_set=object())
        self.found_box = DummyBox(10, 20, 30, 40)
        self.visible_templates = {"Start"}
        self.find_calls = []
        self.clicks = []
        self.swipes = []
        self.relative_swipes = []
        self.width = 1000
        self.height = 500

    def find_one(self, feature_name=None, **kwargs):
        self.find_calls.append((feature_name, kwargs))
        if feature_name in self.visible_templates:
            return self.found_box
        return None

    def click_box(self, box, relative_x=0.5, relative_y=0.5, after_sleep=0):
        self.clicks.append((box, relative_x, relative_y, after_sleep))
        return True

    def swipe_relative(self, from_x, from_y, to_x, to_y, duration=0.5, settle_time=0):
        self.relative_swipes.append((from_x, from_y, to_x, to_y, duration, settle_time))

    def swipe(self, from_x, from_y, to_x, to_y, duration=0.5, after_sleep=0.1, settle_time=0):
        self.swipes.append((from_x, from_y, to_x, to_y, duration, after_sleep, settle_time))


class DummyBox:
    def __init__(self, x, y, width, height):
        self.x = x
        self.y = y
        self.width = width
        self.height = height

    def relative_with_variance(self, relative_x=0.5, relative_y=0.5):
        return int(self.x + self.width * relative_x), int(self.y + self.height * relative_y)


def write_tree(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_loader_empty_directory(tmp_path):
    executor = DummyExecutor()
    loader = BehaviorTreeLoader(executor, DummyApp(), tree_folder=str(tmp_path))

    assert loader.refresh(emit=False) == []
    assert executor.onetime_tasks == []


def test_loader_registers_and_removes_json_tasks(tmp_path):
    executor = DummyExecutor()
    loader = BehaviorTreeLoader(executor, DummyApp(), tree_folder=str(tmp_path))
    tree = create_default_behavior_tree("测试任务")
    tree["description"] = "说明"
    path = tmp_path / "tree.json"
    write_tree(path, tree)

    tasks = loader.refresh(emit=False)

    assert len(tasks) == 1
    assert isinstance(tasks[0], BehaviorTreeTask)
    assert tasks[0].name == "测试任务"
    assert tasks[0].description == "说明"
    assert tasks[0] in executor.onetime_tasks

    path.unlink()
    loader.refresh(emit=False)

    assert executor.onetime_tasks == []
    assert loader.tasks_by_path == {}


def test_loader_invalid_json_does_not_block_valid_tree(tmp_path):
    executor = DummyExecutor()
    loader = BehaviorTreeLoader(executor, DummyApp(), tree_folder=str(tmp_path))
    write_tree(tmp_path / "valid.json", create_default_behavior_tree("有效任务"))
    (tmp_path / "bad.json").write_text("{bad", encoding="utf-8")

    tasks = loader.refresh(emit=False)

    assert [task.name for task in tasks] == ["有效任务"]
    assert len(loader.errors) == 1


def test_loader_registers_multiple_json_and_refreshes_existing_task(tmp_path):
    executor = DummyExecutor()
    loader = BehaviorTreeLoader(executor, DummyApp(), tree_folder=str(tmp_path))
    first = create_default_behavior_tree("第一个")
    second = create_default_behavior_tree("第二个")
    first_path = tmp_path / "a.json"
    second_path = tmp_path / "b.json"
    write_tree(first_path, first)
    write_tree(second_path, second)

    tasks = loader.refresh(emit=False)

    assert [task.name for task in tasks] == ["第一个", "第二个"]
    assert len(executor.onetime_tasks) == 2

    original_task = loader.tasks_by_path[str(first_path)]
    first["name"] = "第一个更新"
    first["description"] = "新说明"
    write_tree(first_path, first)
    loader.refresh(emit=False)

    assert loader.tasks_by_path[str(first_path)] is original_task
    assert original_task.name == "第一个更新"
    assert original_task.description == "新说明"
    assert len(executor.onetime_tasks) == 2


def test_loader_unloads_existing_task_when_json_becomes_invalid(tmp_path):
    executor = DummyExecutor()
    loader = BehaviorTreeLoader(executor, DummyApp(), tree_folder=str(tmp_path))
    path = tmp_path / "tree.json"
    write_tree(path, create_default_behavior_tree("会变坏"))
    loader.refresh(emit=False)
    assert len(executor.onetime_tasks) == 1

    path.write_text("{bad", encoding="utf-8")
    tasks = loader.refresh(emit=False)

    assert tasks == []
    assert executor.onetime_tasks == []
    assert str(path) in loader.errors


def test_loader_persists_missing_uids_for_stable_config_key(tmp_path):
    executor = DummyExecutor()
    loader = BehaviorTreeLoader(executor, DummyApp(), tree_folder=str(tmp_path))
    data = {
        "schemaVersion": 1,
        "name": "缺 UID",
        "root": {
            "type": "sequence",
            "name": "root",
            "children": [],
        },
    }
    path = tmp_path / "tree.json"
    write_tree(path, data)

    loader.refresh(emit=False)

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["uid"]
    assert saved["root"]["uid"]
    assert os.path.basename(loader.tasks_by_path[str(path)].config.config_file) == (
        f"BehaviorTreeTask_{saved['uid'].replace('-', '_')}.json"
    )


def test_validate_rejects_duplicate_uids_and_leaf_children():
    data = create_default_behavior_tree("坏树")
    root_uid = data["root"]["uid"]
    data["root"]["children"] = [
        {
            "uid": root_uid,
            "type": "wait",
            "name": "duplicate",
            "params": {"seconds": 1},
        }
    ]
    with pytest.raises(BehaviorTreeValidationError):
        validate_behavior_tree(data)

    leaf_with_child = create_default_behavior_tree("坏叶子")
    leaf_with_child["root"] = {
        "uid": "root",
        "type": "wait",
        "name": "wait",
        "params": {"seconds": 1},
        "children": [
            {"uid": "child", "type": "wait", "name": "child", "params": {"seconds": 1}}
        ],
    }
    with pytest.raises(BehaviorTreeValidationError):
        validate_behavior_tree(leaf_with_child)


def test_registry_rejects_duplicate_names_by_default():
    registry = BehaviorTreeRegistry()
    registry.register_action("same", lambda context, params: True)
    registry.register_condition("same", lambda context, params: True)

    with pytest.raises(BehaviorTreeValidationError):
        registry.register_action("same", lambda context, params: False)
    with pytest.raises(BehaviorTreeValidationError):
        registry.register_condition("same", lambda context, params: False)

    registry.register_action("same", lambda context, params: False, replace=True)
    assert registry.action("same")(None, {}) is False


def test_registry_exposes_callable_parameter_specs():
    registry = BehaviorTreeRegistry()
    registry.register_action(
        "configured",
        lambda context, params: True,
        params=[BehaviorTreeParamSpec("speed", "float", "Speed", 1.5)],
    )
    registry.register_condition(
        "visible",
        lambda context, params: True,
        params=[BehaviorTreeParamSpec("target", "string", "Target", "")],
    )

    assert registry.action_names() == ["configured"]
    assert registry.condition_names() == ["visible"]
    assert registry.action_spec("configured").params[0].name == "speed"
    assert registry.condition_spec("visible").params[0].label == "Target"


def test_node_types_are_discovered_from_node_type_subclasses():
    specs = behavior_tree_node_type_specs()
    by_type = {spec.node_type: spec for spec in specs}

    assert behavior_tree_supported_node_types() == set(by_type)
    assert by_type["sequence"].category == "Composite Node"
    assert by_type["condition"].category == "Condition Node"
    assert by_type["action"].category == "Action Node"
    assert by_type["retry"].category == "Decorator Node"


def test_register_behavior_tree_extensions_from_config(tmp_path):
    module_path = tmp_path / "bt_ext.py"
    module_path.write_text(
        "def register_behavior_tree(registry):\n"
        "    registry.register_action('custom_action', lambda context, params: True)\n",
        encoding="utf-8",
    )
    sys.path.insert(0, str(tmp_path))
    try:
        registry = BehaviorTreeRegistry()
        register_behavior_tree_extensions({"registry": ["bt_ext"]}, registry)
        assert registry.action("custom_action")(None, {}) is True
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("bt_ext", None)


def test_register_behavior_tree_extensions_reports_bad_entry():
    registry = BehaviorTreeRegistry()

    with pytest.raises(BehaviorTreeValidationError):
        register_behavior_tree_extensions({"registry": [["missing_module_for_bt", "register_behavior_tree"]]}, registry)


def test_selector_ignores_disabled_child_instead_of_short_circuiting():
    registry = BehaviorTreeRegistry()
    calls = []
    registry.register_action("pass", lambda context, params: calls.append("pass") or True)
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "disabled",
        "root": {
            "uid": "selector",
            "type": "selector",
            "name": "selector",
            "children": [
                {
                    "uid": "disabled",
                    "type": "action",
                    "name": "disabled",
                    "enabled": False,
                    "params": {"action": "pass"},
                },
                {
                    "uid": "enabled",
                    "type": "action",
                    "name": "enabled",
                    "params": {"action": "pass"},
                },
            ],
        },
    }

    status = BehaviorTreeRunner(DummyTask(), tree, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["pass"]


def test_builtin_template_visible_and_click_template_use_task_api():
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "builtins",
        "root": {
            "uid": "root",
            "type": "sequence",
            "name": "root",
            "children": [
                {
                    "uid": "visible",
                    "type": "condition",
                    "name": "visible",
                    "params": {"condition": "template_visible", "template": "Start", "threshold": 0.7},
                },
                {
                    "uid": "click",
                    "type": "action",
                    "name": "click",
                    "params": {
                        "action": "click_template",
                        "template": "Start",
                        "relative_x": 0.25,
                        "relative_y": 0.75,
                        "after_sleep": 1,
                    },
                },
            ],
        },
    }

    task = TemplateTask()
    status = BehaviorTreeRunner(task, tree).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert [call[0] for call in task.find_calls] == ["Start", "Start"]
    assert task.find_calls[0][1]["threshold"] == 0.7
    assert task.clicks == [(task.found_box, 0.25, 0.75, 1.0)]


def test_builtin_templates_visible_checks_all_templates():
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "template list",
        "root": {
            "uid": "root",
            "type": "condition",
            "name": "all visible",
            "params": {
                "condition": "templates_visible",
                "templates": ["Start", "Confirm"],
            },
        },
    }

    task = TemplateTask()
    task.visible_templates = {"Start", "Confirm"}

    assert BehaviorTreeRunner(task, tree).run() == BehaviorTreeStatus.SUCCESS
    assert [call[0] for call in task.find_calls] == ["Start", "Confirm"]

    task = TemplateTask()
    task.visible_templates = {"Start"}

    assert BehaviorTreeRunner(task, tree).run() == BehaviorTreeStatus.FAILURE


def test_repeat_until_can_require_successful_iterations_before_until_status():
    registry = BehaviorTreeRegistry()
    calls = []

    def fail_immediately(context, params):
        calls.append("fail")
        return False

    registry.register_action("fail_immediately", fail_immediately)
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "repeat guard",
        "root": {
            "uid": "repeat",
            "type": "repeat_until",
            "name": "repeat",
            "params": {
                "until": BehaviorTreeStatus.FAILURE,
                "max_times": 3,
                "interval": 0,
                "min_successes": 1,
            },
            "children": [
                {
                    "uid": "child",
                    "type": "action",
                    "name": "child",
                    "params": {"action": "fail_immediately"},
                }
            ],
        },
    }

    task = DummyTask()

    assert BehaviorTreeRunner(task, tree, registry).run() == BehaviorTreeStatus.FAILURE
    assert calls == ["fail"]
    assert task.info["Repeat Successes"] == "0/1"


def test_screen_detection_and_drag_actions_use_task_api():
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "screen drag",
        "screens": {
            "Home": {"all": ["Start"]},
            "Bag": {"all": ["BagTitle"]},
        },
        "root": {
            "uid": "root",
            "type": "sequence",
            "name": "root",
            "children": [
                {
                    "uid": "detect",
                    "type": "action",
                    "name": "detect",
                    "params": {"action": "detect_screen"},
                },
                {
                    "uid": "screen",
                    "type": "condition",
                    "name": "screen",
                    "params": {"condition": "current_screen_is", "screen": "Home", "detect": False},
                },
                {
                    "uid": "drag",
                    "type": "action",
                    "name": "drag",
                    "params": {
                        "action": "drag_relative",
                        "from_x": 0.1,
                        "from_y": 0.2,
                        "to_x": 0.8,
                        "to_y": 0.9,
                        "duration": 0.3,
                        "settle_time": 0.4,
                        "after_sleep": 0.5,
                    },
                },
                {
                    "uid": "drag-template",
                    "type": "action",
                    "name": "drag template",
                    "params": {
                        "action": "drag_template_to_relative",
                        "template": "Start",
                        "relative_x": 0.5,
                        "relative_y": 0.5,
                        "to_x": 0.4,
                        "to_y": 0.6,
                    },
                },
            ],
        },
    }

    task = TemplateTask()
    status = BehaviorTreeRunner(task, tree).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert task.info["Current Screen"] == "Home"
    assert task.relative_swipes == [(0.1, 0.2, 0.8, 0.9, 0.3, 0.4)]
    assert task.slept == [0.5]
    assert task.swipes == [(25, 40, 400, 300, 0.5, 0.1, 0)]


def test_drag_template_to_template_uses_source_and_target_boxes():
    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "drag template to template",
        "root": {
            "uid": "root",
            "type": "action",
            "name": "drag",
            "params": {
                "action": "drag_template_to_template",
                "source_template": "Wheat",
                "target_template": "Field",
                "source_relative_x": 0.5,
                "source_relative_y": 0.5,
                "target_relative_x": 0.25,
                "target_relative_y": 0.75,
                "duration": 0.4,
                "after_sleep": 0.6,
            },
        },
    }

    task = TemplateTask()
    task.visible_templates = {"Wheat", "Field"}
    task.find_one = lambda feature_name=None, **kwargs: {
        "Wheat": DummyBox(10, 20, 40, 60),
        "Field": DummyBox(100, 200, 80, 120),
    }.get(feature_name)

    status = BehaviorTreeRunner(task, tree).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert task.swipes == [(30, 50, 120, 290, 0.4, 0.6, 0)]


def test_runner_sequence_selector_retry_timeout_and_actions():
    registry = BehaviorTreeRegistry()
    calls = []
    visible = {"ok": False}

    registry.register_condition("visible", lambda context, params: visible["ok"])

    def pass_action(context, params):
        calls.append(params.get("label", "pass"))
        return True

    def fail_once(context, params):
        calls.append("fail_once")
        if calls.count("fail_once") == 1:
            return False
        return True

    registry.register_action("pass", pass_action)
    registry.register_action("fail_once", fail_once)
    registry.register_action("wait", lambda context, params: context.task.sleep(params.get("seconds", 0)) or True)
    registry.register_action("screenshot", lambda context, params: context.task.screenshot(params["name"]) or True)

    tree = {
        "schemaVersion": 1,
        "uid": "tree",
        "name": "runner",
        "root": {
            "uid": "root",
            "type": "sequence",
            "name": "root",
            "children": [
                {
                    "uid": "selector",
                    "type": "selector",
                    "name": "selector",
                    "children": [
                        {"uid": "cond", "type": "condition", "name": "cond", "params": {"condition": "visible"}},
                        {"uid": "act", "type": "action", "name": "act", "params": {"action": "pass", "label": "fallback"}},
                    ],
                },
                {
                    "uid": "retry",
                    "type": "retry",
                    "name": "retry",
                    "params": {"times": 2},
                    "children": [
                        {"uid": "fail-once", "type": "action", "name": "fail once", "params": {"action": "fail_once"}}
                    ],
                },
                {
                    "uid": "timeout",
                    "type": "timeout",
                    "name": "timeout",
                    "params": {"seconds": 0.1, "interval": 0},
                    "children": [
                        {"uid": "shot", "type": "screenshot", "name": "shot", "params": {"name": "runner_shot"}}
                    ],
                },
            ],
        },
    }

    task = DummyTask()
    status = BehaviorTreeRunner(task, tree, registry).run()

    assert status == BehaviorTreeStatus.SUCCESS
    assert calls == ["fallback", "fail_once", "fail_once"]
    assert task.shots == [("runner_shot", False)]
    assert task.info["Behavior Tree Result"] == BehaviorTreeStatus.SUCCESS
