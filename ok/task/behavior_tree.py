import copy
import importlib
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import cv2
from qfluentwidgets import FluentIcon

from ok.gui.Communicate import communicate
from ok.task.task import BaseTask
from ok.util.config import Config
from ok.util.file import sanitize_filename
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)


class BehaviorTreeStatus:
    IDLE = "idle"
    RUNNING = "running"
    SUCCESS = "success"
    FAILURE = "failure"
    ERROR = "error"
    SKIPPED = "skipped"


class BehaviorTreeValidationError(ValueError):
    pass


@dataclass(frozen=True)
class BehaviorTreeParamSpec:
    name: str
    value_type: str = "string"
    label: str | None = None
    default: object = None
    required: bool = False
    choices: tuple | list | Callable[[], list] | None = None
    help: str = ""


@dataclass(frozen=True)
class BehaviorTreeCallableSpec:
    name: str
    params: tuple[BehaviorTreeParamSpec, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class BehaviorTreeNodeTypeSpec:
    node_type: str
    category: str
    label: str
    params: tuple[BehaviorTreeParamSpec, ...] = ()


class BehaviorTreeNodeType:
    node_type = ""
    category = ""
    label = ""
    params: tuple[BehaviorTreeParamSpec, ...] = ()

    @classmethod
    def spec(cls) -> BehaviorTreeNodeTypeSpec:
        return BehaviorTreeNodeTypeSpec(cls.node_type, cls.category, cls.label, tuple(cls.params))


class SequenceNodeType(BehaviorTreeNodeType):
    node_type = "sequence"
    category = "Composite Node"
    label = "Sequence"


class SelectorNodeType(BehaviorTreeNodeType):
    node_type = "selector"
    category = "Composite Node"
    label = "Selector"


class ConditionNodeType(BehaviorTreeNodeType):
    node_type = "condition"
    category = "Condition Node"
    label = "Condition"


class ActionNodeType(BehaviorTreeNodeType):
    node_type = "action"
    category = "Action Node"
    label = "Action"


class WaitNodeType(BehaviorTreeNodeType):
    node_type = "wait"
    category = "Action Node"
    label = "Wait"


class ScreenshotNodeType(BehaviorTreeNodeType):
    node_type = "screenshot"
    category = "Action Node"
    label = "Screenshot"


class RepeatUntilNodeType(BehaviorTreeNodeType):
    node_type = "repeat_until"
    category = "Decorator Node"
    label = "Repeat Until"
    params = (
        BehaviorTreeParamSpec("until", "choice", "Until", BehaviorTreeStatus.SUCCESS, choices=[
            BehaviorTreeStatus.SUCCESS,
            BehaviorTreeStatus.FAILURE,
            BehaviorTreeStatus.ERROR,
        ]),
        BehaviorTreeParamSpec("max_times", "int", "Max Times", 3),
        BehaviorTreeParamSpec("timeout_seconds", "float", "Timeout Seconds", 0),
        BehaviorTreeParamSpec("interval", "float", "Interval", 1),
        BehaviorTreeParamSpec("min_successes", "int", "Min Successes", 0),
    )


class RetryNodeType(BehaviorTreeNodeType):
    node_type = "retry"
    category = "Decorator Node"
    label = "Retry"
    params = (
        BehaviorTreeParamSpec("times", "int", "Times", 3),
        BehaviorTreeParamSpec("interval", "float", "Interval", 1),
    )


class TimeoutNodeType(BehaviorTreeNodeType):
    node_type = "timeout"
    category = "Decorator Node"
    label = "Timeout"
    params = (
        BehaviorTreeParamSpec("seconds", "float", "Seconds", 10),
        BehaviorTreeParamSpec("interval", "float", "Interval", 0.5),
    )


def _node_type_classes():
    def visit(cls):
        found = []
        for subclass in cls.__subclasses__():
            found.append(subclass)
            found.extend(visit(subclass))
        return found

    return visit(BehaviorTreeNodeType)


def behavior_tree_node_type_specs() -> list[BehaviorTreeNodeTypeSpec]:
    category_order = {
        "Composite Node": 0,
        "Condition Node": 1,
        "Action Node": 2,
        "Decorator Node": 3,
    }
    specs = [cls.spec() for cls in _node_type_classes() if cls.node_type]
    return sorted(specs, key=lambda spec: (category_order.get(spec.category, 99), spec.category, spec.label))


def behavior_tree_supported_node_types() -> set[str]:
    return {spec.node_type for spec in behavior_tree_node_type_specs()}


def behavior_tree_node_type_spec(node_type: str) -> BehaviorTreeNodeTypeSpec | None:
    return next((spec for spec in behavior_tree_node_type_specs() if spec.node_type == node_type), None)


@dataclass
class BehaviorTreeContext:
    task: BaseTask
    tree: dict
    blackboard: dict = field(default_factory=dict)
    statuses: dict = field(default_factory=dict)
    current_uid: str | None = None
    last_screenshot_name: str | None = None

    def set_status(self, node: dict, status: str, message: str = "", result=None):
        uid = node.get("uid") or node.get("name") or "<unknown>"
        self.current_uid = uid
        self.statuses[uid] = status
        self.task.info_set("Current Node", node.get("name") or uid)
        self.task.info_set("Node Status", status)
        if message:
            self.task.info_set("Node Message", message)
        self.task.info_set("Behavior Tree Status", dict(self.statuses))
        communicate.behavior_tree_node_status.emit(self.task, {
            "tree_uid": self.tree.get("uid"),
            "node_uid": uid,
            "node_type": node.get("type"),
            "status": status,
            "message": message,
            "result": result,
            "statuses": dict(self.statuses),
        })


class BehaviorTreeRegistry:
    def __init__(self):
        self.conditions: dict[str, Callable[[BehaviorTreeContext, dict], bool]] = {}
        self.actions: dict[str, Callable[[BehaviorTreeContext, dict], bool | None]] = {}
        self.condition_specs: dict[str, BehaviorTreeCallableSpec] = {}
        self.action_specs: dict[str, BehaviorTreeCallableSpec] = {}

    def register_condition(
            self,
            name: str,
            func: Callable[[BehaviorTreeContext, dict], bool],
            replace=False,
            params: list[BehaviorTreeParamSpec] | tuple[BehaviorTreeParamSpec, ...] | None = None,
            description: str = "",
    ):
        if not replace and name in self.conditions:
            raise BehaviorTreeValidationError(f"Behavior tree condition already registered: {name}")
        self.conditions[name] = func
        self.condition_specs[name] = BehaviorTreeCallableSpec(name, tuple(params or ()), description)

    def register_action(
            self,
            name: str,
            func: Callable[[BehaviorTreeContext, dict], bool | None],
            replace=False,
            params: list[BehaviorTreeParamSpec] | tuple[BehaviorTreeParamSpec, ...] | None = None,
            description: str = "",
    ):
        if not replace and name in self.actions:
            raise BehaviorTreeValidationError(f"Behavior tree action already registered: {name}")
        self.actions[name] = func
        self.action_specs[name] = BehaviorTreeCallableSpec(name, tuple(params or ()), description)

    def condition(self, name: str):
        if name not in self.conditions:
            raise BehaviorTreeValidationError(f"Unknown behavior tree condition: {name}")
        return self.conditions[name]

    def action(self, name: str):
        if name not in self.actions:
            raise BehaviorTreeValidationError(f"Unknown behavior tree action: {name}")
        return self.actions[name]

    def condition_spec(self, name: str) -> BehaviorTreeCallableSpec:
        return self.condition_specs.get(name, BehaviorTreeCallableSpec(name))

    def action_spec(self, name: str) -> BehaviorTreeCallableSpec:
        return self.action_specs.get(name, BehaviorTreeCallableSpec(name))

    def condition_names(self) -> list[str]:
        return sorted(self.conditions.keys())

    def action_names(self) -> list[str]:
        return sorted(self.actions.keys())


TEMPLATE_PARAMS = (
    BehaviorTreeParamSpec("template", "template", "Template", "", True),
    BehaviorTreeParamSpec("threshold", "float", "Threshold", 0),
    BehaviorTreeParamSpec("box", "json", "Box", None),
    BehaviorTreeParamSpec("horizontal_variance", "float", "Horizontal Variance", 0),
    BehaviorTreeParamSpec("vertical_variance", "float", "Vertical Variance", 0),
    BehaviorTreeParamSpec("use_gray_scale", "bool", "Use Gray Scale", False),
)

SCREEN_PARAMS = (
    BehaviorTreeParamSpec("screen", "screen", "Screen", "", True),
    BehaviorTreeParamSpec("threshold", "float", "Threshold", 0),
    BehaviorTreeParamSpec("allow_unknown", "bool", "Allow Unknown", False),
)


def behavior_tree_node_param_specs(node: dict, registry: BehaviorTreeRegistry | None = None) -> list[BehaviorTreeParamSpec]:
    registry = registry or default_behavior_tree_registry
    node_type = node.get("type")
    params = node.get("params") or {}
    if node_type == "condition":
        condition_name = params.get("condition") or params.get("name")
        specs = [
            BehaviorTreeParamSpec("condition", "choice", "Condition", condition_name, True, registry.condition_names),
        ]
        if condition_name:
            specs.extend(registry.condition_spec(condition_name).params)
        return specs
    if node_type == "action":
        action_name = params.get("action") or params.get("name")
        specs = [
            BehaviorTreeParamSpec("action", "choice", "Action", action_name, True, registry.action_names),
        ]
        if action_name:
            specs.extend(registry.action_spec(action_name).params)
        return specs
    if node_type == "wait":
        return list(registry.action_spec("wait").params)
    if node_type == "screenshot":
        return list(registry.action_spec("screenshot").params)
    spec = behavior_tree_node_type_spec(node_type)
    return list(spec.params if spec else ())


def _template_name(params: dict):
    return params.get("template") or params.get("feature") or params.get("name")


def _template_params(params: dict, template: str):
    scoped = dict(params)
    scoped["template"] = template
    return scoped


def _find_template(context: BehaviorTreeContext, params: dict):
    if context.task.executor.feature_set is None:
        raise BehaviorTreeValidationError("template node requires template_matching FeatureSet")
    template = _template_name(params)
    if not template:
        raise BehaviorTreeValidationError("template_visible/click_template requires params.template")
    box = params.get("box")
    threshold = float(params.get("threshold", 0) or 0)
    horizontal_variance = float(params.get("horizontal_variance", 0) or 0)
    vertical_variance = float(params.get("vertical_variance", 0) or 0)
    use_gray_scale = bool(params.get("use_gray_scale", False))
    found = context.task.find_one(
        template,
        horizontal_variance=horizontal_variance,
        vertical_variance=vertical_variance,
        threshold=threshold,
        use_gray_scale=use_gray_scale,
        box=box,
    )
    context.blackboard["last_template"] = template
    context.blackboard["last_box"] = found
    return found


def _template_visible(context: BehaviorTreeContext, template: str, params: dict) -> bool:
    return _find_template(context, _template_params(params, template)) is not None


def _screen_definition(context: BehaviorTreeContext, screen_name: str):
    screens = context.tree.get("screens") or {}
    if screen_name not in screens:
        raise BehaviorTreeValidationError(f"Unknown behavior tree screen: {screen_name}")
    definition = screens[screen_name]
    if isinstance(definition, list):
        return {"all": definition}
    if not isinstance(definition, dict):
        raise BehaviorTreeValidationError(f"Screen definition must be object or list: {screen_name}")
    return definition


def _screen_matches(context: BehaviorTreeContext, screen_name: str, params: dict) -> bool:
    definition = _screen_definition(context, screen_name)
    all_templates = definition.get("all") or definition.get("templates") or []
    any_templates = definition.get("any") or []
    none_templates = definition.get("none") or []
    if isinstance(all_templates, str):
        all_templates = [all_templates]
    if isinstance(any_templates, str):
        any_templates = [any_templates]
    if isinstance(none_templates, str):
        none_templates = [none_templates]

    for template in all_templates:
        if not _template_visible(context, template, params):
            return False
    if any_templates and not any(_template_visible(context, template, params) for template in any_templates):
        return False
    if none_templates and any(_template_visible(context, template, params) for template in none_templates):
        return False
    return bool(all_templates or any_templates)


def _condition_template_visible(context: BehaviorTreeContext, params: dict) -> bool:
    return _find_template(context, params) is not None


def _condition_templates_visible(context: BehaviorTreeContext, params: dict) -> bool:
    templates = params.get("templates") or []
    if isinstance(templates, str):
        templates = [templates]
    templates = [template for template in templates if template]
    if not templates:
        raise BehaviorTreeValidationError("templates_visible requires params.templates")
    return all(_template_visible(context, template, params) for template in templates)


def _condition_screen_matches(context: BehaviorTreeContext, params: dict) -> bool:
    screen = params.get("screen") or params.get("name")
    if not screen:
        raise BehaviorTreeValidationError("screen_matches requires params.screen")
    matched = _screen_matches(context, screen, params)
    if matched:
        context.blackboard["current_screen"] = screen
        context.task.info_set("Current Screen", screen)
    return matched


def _condition_current_screen_is(context: BehaviorTreeContext, params: dict) -> bool:
    screen = params.get("screen") or params.get("name")
    if not screen:
        raise BehaviorTreeValidationError("current_screen_is requires params.screen")
    if params.get("detect", True):
        return _condition_screen_matches(context, params)
    return context.blackboard.get("current_screen") == screen


def _action_click_template(context: BehaviorTreeContext, params: dict) -> bool:
    box = _find_template(context, params)
    if box is None:
        return False
    relative_x = float(params.get("relative_x", 0.5))
    relative_y = float(params.get("relative_y", 0.5))
    after_sleep = float(params.get("after_sleep", 0))
    context.task.click_box(box, relative_x=relative_x, relative_y=relative_y, after_sleep=after_sleep)
    return True


def _action_relative_click(context: BehaviorTreeContext, params: dict) -> bool:
    x = float(params.get("x", 0.5))
    y = float(params.get("y", 0.5))
    after_sleep = float(params.get("after_sleep", 0))
    context.task.click_relative(x, y, after_sleep=after_sleep, name=params.get("name"))
    return True


def _action_drag_relative(context: BehaviorTreeContext, params: dict) -> bool:
    from_x = float(params.get("from_x", params.get("x1", 0.5)))
    from_y = float(params.get("from_y", params.get("y1", 0.5)))
    to_x = float(params.get("to_x", params.get("x2", 0.5)))
    to_y = float(params.get("to_y", params.get("y2", 0.5)))
    duration = float(params.get("duration", 0.5))
    settle_time = float(params.get("settle_time", 0))
    after_sleep = float(params.get("after_sleep", 0.1))
    context.task.swipe_relative(from_x, from_y, to_x, to_y, duration=duration, settle_time=settle_time)
    if after_sleep > 0:
        context.task.sleep(after_sleep)
    return True


def _action_drag_template_to_relative(context: BehaviorTreeContext, params: dict) -> bool:
    box = _find_template(context, params)
    if box is None:
        return False
    relative_x = float(params.get("relative_x", 0.5))
    relative_y = float(params.get("relative_y", 0.5))
    to_x = float(params.get("to_x", params.get("target_x", 0.5)))
    to_y = float(params.get("to_y", params.get("target_y", 0.5)))
    duration = float(params.get("duration", 0.5))
    settle_time = float(params.get("settle_time", 0))
    after_sleep = float(params.get("after_sleep", 0.1))
    from_x, from_y = box.relative_with_variance(relative_x, relative_y)
    context.task.swipe(
        from_x,
        from_y,
        int(context.task.width * to_x),
        int(context.task.height * to_y),
        duration=duration,
        after_sleep=after_sleep,
        settle_time=settle_time,
    )
    return True


def _action_drag_template_to_template(context: BehaviorTreeContext, params: dict) -> bool:
    source_template = params.get("source_template") or params.get("from_template") or params.get("template")
    target_template = params.get("target_template") or params.get("to_template")
    if not source_template or not target_template:
        raise BehaviorTreeValidationError("drag_template_to_template requires source_template and target_template")
    source_box = _find_template(context, _template_params(params, source_template))
    if source_box is None:
        return False
    target_box = _find_template(context, _template_params(params, target_template))
    if target_box is None:
        return False
    source_relative_x = float(params.get("source_relative_x", params.get("relative_x", 0.5)))
    source_relative_y = float(params.get("source_relative_y", params.get("relative_y", 0.5)))
    target_relative_x = float(params.get("target_relative_x", 0.5))
    target_relative_y = float(params.get("target_relative_y", 0.5))
    duration = float(params.get("duration", 0.5))
    settle_time = float(params.get("settle_time", 0))
    after_sleep = float(params.get("after_sleep", 0.2))
    from_x, from_y = source_box.relative_with_variance(source_relative_x, source_relative_y)
    to_x, to_y = target_box.relative_with_variance(target_relative_x, target_relative_y)
    context.task.swipe(
        from_x,
        from_y,
        to_x,
        to_y,
        duration=duration,
        after_sleep=after_sleep,
        settle_time=settle_time,
    )
    return True


def _action_detect_screen(context: BehaviorTreeContext, params: dict) -> bool:
    screens = context.tree.get("screens") or {}
    targets = params.get("screens") or params.get("screen") or list(screens.keys())
    if isinstance(targets, str):
        targets = [targets]
    for screen in targets:
        if _screen_matches(context, screen, params):
            context.blackboard["current_screen"] = screen
            context.task.info_set("Current Screen", screen)
            return True
    context.blackboard["current_screen"] = None
    context.task.info_set("Current Screen", "")
    return bool(params.get("allow_unknown", False))


def _action_wait(context: BehaviorTreeContext, params: dict) -> bool:
    seconds = float(params.get("seconds", params.get("duration", 1)))
    context.task.sleep(max(0, seconds))
    return True


def _action_screenshot(context: BehaviorTreeContext, params: dict) -> bool:
    name = params.get("name") or f"behavior_tree_{context.tree.get('uid', 'tree')}"
    frame = context.task.frame
    context.task.screenshot(name, frame=frame, show_box=bool(params.get("show_box", False)))
    path = save_behavior_tree_frame(context.task, name, frame)
    context.last_screenshot_name = name
    context.task.info_set("Last Screenshot", name)
    if path:
        context.task.info_set("Last Screenshot Path", path)
    communicate.behavior_tree_screenshot.emit(context.task, name, frame)
    return True


def save_behavior_tree_frame(task, name, frame):
    if frame is None:
        return None
    try:
        config = getattr(getattr(task, "executor", None), "config", {}) or {}
        root = config.get("screenshots_folder") or "screenshots"
        folder = os.path.join(root, "behavior_tree")
        os.makedirs(folder, exist_ok=True)
        timestamp = datetime.now().strftime("%H-%M-%S.%f")[:-3]
        file_name = sanitize_filename(f"{timestamp}_{name}.png")
        path = os.path.abspath(os.path.join(folder, file_name))
        if cv2.imwrite(path, frame):
            return path
    except Exception as exc:
        logger.warning(f"save behavior tree frame failed: {exc}")
    return None


default_behavior_tree_registry = BehaviorTreeRegistry()
default_behavior_tree_registry.register_condition(
    "template_visible",
    _condition_template_visible,
    params=TEMPLATE_PARAMS,
)
default_behavior_tree_registry.register_condition(
    "templates_visible",
    _condition_templates_visible,
    params=(
        BehaviorTreeParamSpec("templates", "template_list", "Template Annotations", [], True),
        BehaviorTreeParamSpec("threshold", "float", "Threshold", 0),
        BehaviorTreeParamSpec("box", "json", "Box", None),
        BehaviorTreeParamSpec("horizontal_variance", "float", "Horizontal Variance", 0),
        BehaviorTreeParamSpec("vertical_variance", "float", "Vertical Variance", 0),
        BehaviorTreeParamSpec("use_gray_scale", "bool", "Use Gray Scale", False),
    ),
)
default_behavior_tree_registry.register_condition(
    "screen_matches",
    _condition_screen_matches,
    params=SCREEN_PARAMS,
)
default_behavior_tree_registry.register_condition(
    "current_screen_is",
    _condition_current_screen_is,
    params=(
        BehaviorTreeParamSpec("screen", "screen", "Screen", "", True),
        BehaviorTreeParamSpec("detect", "bool", "Detect", True),
        BehaviorTreeParamSpec("threshold", "float", "Threshold", 0),
    ),
)
default_behavior_tree_registry.register_action(
    "click_template",
    _action_click_template,
    params=(
        *TEMPLATE_PARAMS,
        BehaviorTreeParamSpec("relative_x", "float", "Relative X", 0.5),
        BehaviorTreeParamSpec("relative_y", "float", "Relative Y", 0.5),
        BehaviorTreeParamSpec("after_sleep", "float", "After Sleep", 0),
    ),
)
default_behavior_tree_registry.register_action(
    "relative_click",
    _action_relative_click,
    params=(
        BehaviorTreeParamSpec("x", "float", "X", 0.5),
        BehaviorTreeParamSpec("y", "float", "Y", 0.5),
        BehaviorTreeParamSpec("after_sleep", "float", "After Sleep", 0),
        BehaviorTreeParamSpec("name", "string", "Name", ""),
    ),
)
default_behavior_tree_registry.register_action(
    "drag_relative",
    _action_drag_relative,
    params=(
        BehaviorTreeParamSpec("from_x", "float", "From X", 0.5),
        BehaviorTreeParamSpec("from_y", "float", "From Y", 0.8),
        BehaviorTreeParamSpec("to_x", "float", "To X", 0.5),
        BehaviorTreeParamSpec("to_y", "float", "To Y", 0.2),
        BehaviorTreeParamSpec("duration", "float", "Duration", 0.5),
        BehaviorTreeParamSpec("settle_time", "float", "Settle Time", 0),
        BehaviorTreeParamSpec("after_sleep", "float", "After Sleep", 0.1),
    ),
)
default_behavior_tree_registry.register_action(
    "drag_template_to_relative",
    _action_drag_template_to_relative,
    params=(
        *TEMPLATE_PARAMS,
        BehaviorTreeParamSpec("relative_x", "float", "Relative X", 0.5),
        BehaviorTreeParamSpec("relative_y", "float", "Relative Y", 0.5),
        BehaviorTreeParamSpec("to_x", "float", "To X", 0.5),
        BehaviorTreeParamSpec("to_y", "float", "To Y", 0.5),
        BehaviorTreeParamSpec("duration", "float", "Duration", 0.5),
        BehaviorTreeParamSpec("settle_time", "float", "Settle Time", 0),
        BehaviorTreeParamSpec("after_sleep", "float", "After Sleep", 0.1),
    ),
)
default_behavior_tree_registry.register_action(
    "drag_template_to_template",
    _action_drag_template_to_template,
    params=(
        BehaviorTreeParamSpec("source_template", "template", "Source Template", "", True),
        BehaviorTreeParamSpec("target_template", "template", "Target Template", "", True),
        BehaviorTreeParamSpec("source_relative_x", "float", "Source Relative X", 0.5),
        BehaviorTreeParamSpec("source_relative_y", "float", "Source Relative Y", 0.5),
        BehaviorTreeParamSpec("target_relative_x", "float", "Target Relative X", 0.5),
        BehaviorTreeParamSpec("target_relative_y", "float", "Target Relative Y", 0.5),
        BehaviorTreeParamSpec("threshold", "float", "Threshold", 0),
        BehaviorTreeParamSpec("duration", "float", "Duration", 0.5),
        BehaviorTreeParamSpec("settle_time", "float", "Settle Time", 0),
        BehaviorTreeParamSpec("after_sleep", "float", "After Sleep", 0.2),
    ),
)
default_behavior_tree_registry.register_action(
    "detect_screen",
    _action_detect_screen,
    params=(
        BehaviorTreeParamSpec("screens", "json", "Screens", None),
        BehaviorTreeParamSpec("threshold", "float", "Threshold", 0),
        BehaviorTreeParamSpec("allow_unknown", "bool", "Allow Unknown", False),
    ),
)
default_behavior_tree_registry.register_action(
    "wait",
    _action_wait,
    params=(BehaviorTreeParamSpec("seconds", "float", "Seconds", 1),),
)
default_behavior_tree_registry.register_action(
    "screenshot",
    _action_screenshot,
    params=(
        BehaviorTreeParamSpec("name", "string", "Name", "behavior_tree_screenshot"),
        BehaviorTreeParamSpec("show_box", "bool", "Show Box", False),
    ),
)


def register_behavior_tree_extensions(config: dict | None, registry: BehaviorTreeRegistry | None = None):
    """Import project extension modules and let them register named behavior tree functions."""
    registry = registry or default_behavior_tree_registry
    if not config:
        return registry
    entries = config.get("registry") or config.get("registries") or config.get("registry_modules") or []
    if isinstance(entries, (str, tuple)):
        entries = [entries]
    for entry in entries:
        if isinstance(entry, str):
            module_name = entry
            function_name = "register_behavior_tree"
        elif isinstance(entry, (list, tuple)) and len(entry) == 2:
            module_name, function_name = entry
        else:
            raise BehaviorTreeValidationError(f"Invalid behavior_tree registry entry: {entry}")
        try:
            module = importlib.import_module(module_name)
        except Exception as e:
            raise BehaviorTreeValidationError(f"Failed to import behavior tree registry module {module_name}: {e}") from e
        register = getattr(module, function_name, None)
        if register is None:
            raise BehaviorTreeValidationError(
                f"Behavior tree registry module {module_name} has no {function_name}(registry) function"
            )
        register(registry)
        logger.info(f"Registered behavior tree extensions from {module_name}.{function_name}")
    return registry


class BehaviorTreeRunner:
    COMPOSITE_NODES = {"selector", "sequence"}
    DECORATOR_NODES = {"repeat_until", "retry", "timeout"}
    LEAF_NODES = {"condition", "action", "wait", "screenshot"}
    SUPPORTED_NODES = behavior_tree_supported_node_types()

    def __init__(self, task: BaseTask, tree: dict, registry: BehaviorTreeRegistry | None = None):
        self.task = task
        self.tree = tree
        self.registry = registry or default_behavior_tree_registry
        self.context = BehaviorTreeContext(
            task=task,
            tree=tree,
            blackboard=copy.deepcopy(tree.get("blackboard") or {}),
        )

    def run(self) -> str:
        root = self.tree["root"]
        self.task.info_set("Behavior Tree", self.tree.get("name", ""))
        status = self.tick(root)
        self.task.info_set("Behavior Tree Result", status)
        return status

    def tick(self, node: dict) -> str:
        if not node.get("enabled", True):
            self.context.set_status(node, BehaviorTreeStatus.SKIPPED)
            return BehaviorTreeStatus.SKIPPED

        self.context.set_status(node, BehaviorTreeStatus.RUNNING)
        try:
            node_type = node.get("type")
            if node_type == "selector":
                status = self._selector(node)
            elif node_type == "sequence":
                status = self._sequence(node)
            elif node_type == "condition":
                status = self._condition(node)
            elif node_type == "action":
                status = self._action(node)
            elif node_type == "wait":
                status = self._call_action("wait", node)
            elif node_type == "screenshot":
                status = self._call_action("screenshot", node)
            elif node_type == "retry":
                status = self._retry(node)
            elif node_type == "repeat_until":
                status = self._repeat_until(node)
            elif node_type == "timeout":
                status = self._timeout(node)
            else:
                raise BehaviorTreeValidationError(f"Unsupported behavior tree node type: {node_type}")
        except Exception as e:
            self.context.set_status(node, BehaviorTreeStatus.ERROR, str(e))
            raise

        self.context.set_status(node, status, result=status)
        return status

    def _children(self, node: dict) -> list[dict]:
        return list(node.get("children") or [])

    def _single_child(self, node: dict) -> dict:
        children = self._children(node)
        if len(children) != 1:
            raise BehaviorTreeValidationError(f"{node.get('type')} requires exactly one child")
        return children[0]

    def _selector(self, node: dict) -> str:
        saw_failure = False
        for child in self._children(node):
            status = self.tick(child)
            if status == BehaviorTreeStatus.SUCCESS:
                return BehaviorTreeStatus.SUCCESS
            if status == BehaviorTreeStatus.ERROR:
                return status
            if status == BehaviorTreeStatus.FAILURE:
                saw_failure = True
        if not saw_failure:
            return BehaviorTreeStatus.SKIPPED
        return BehaviorTreeStatus.FAILURE

    def _sequence(self, node: dict) -> str:
        saw_runnable = False
        for child in self._children(node):
            status = self.tick(child)
            if status == BehaviorTreeStatus.SKIPPED:
                continue
            saw_runnable = True
            if status != BehaviorTreeStatus.SUCCESS:
                return status
            if not child.get("instant", True):
                self.task.sleep(float(child.get("params", {}).get("tick_interval", 0.1)))
        if not saw_runnable:
            return BehaviorTreeStatus.SKIPPED
        return BehaviorTreeStatus.SUCCESS

    def _condition(self, node: dict) -> str:
        params = node.get("params") or {}
        name = params.get("condition") or params.get("name")
        if not name:
            raise BehaviorTreeValidationError("condition node requires params.condition")
        ok = self.registry.condition(name)(self.context, params)
        return BehaviorTreeStatus.SUCCESS if ok else BehaviorTreeStatus.FAILURE

    def _action(self, node: dict) -> str:
        params = node.get("params") or {}
        name = params.get("action") or params.get("name")
        if not name:
            raise BehaviorTreeValidationError("action node requires params.action")
        return self._call_action(name, node)

    def _call_action(self, name: str, node: dict) -> str:
        params = node.get("params") or {}
        ok = self.registry.action(name)(self.context, params)
        return BehaviorTreeStatus.SUCCESS if ok is not False else BehaviorTreeStatus.FAILURE

    def _retry(self, node: dict) -> str:
        params = node.get("params") or {}
        times = max(1, int(params.get("times", params.get("count", 1))))
        interval = max(0, float(params.get("interval", 0)))
        child = self._single_child(node)
        last_status = BehaviorTreeStatus.FAILURE
        for index in range(times):
            self.task.info_set("Retry", f"{index + 1}/{times}")
            last_status = self.tick(child)
            if last_status == BehaviorTreeStatus.SUCCESS:
                return last_status
            if interval:
                self.task.sleep(interval)
        return last_status

    def _repeat_until(self, node: dict) -> str:
        params = node.get("params") or {}
        until = params.get("until", BehaviorTreeStatus.SUCCESS)
        max_times = int(params.get("max_times", params.get("times", 1)))
        timeout_seconds = float(params.get("timeout_seconds", params.get("timeout", 0)) or 0)
        interval = max(0, float(params.get("interval", 0)))
        child = self._single_child(node)
        start = time.time()
        count = 0
        success_count = 0
        min_successes = max(0, int(params.get("min_successes", 0) or 0))
        last_status = BehaviorTreeStatus.FAILURE
        while True:
            count += 1
            self.task.info_set("Repeat", str(count))
            last_status = self.tick(child)
            if last_status == BehaviorTreeStatus.SUCCESS:
                success_count += 1
            if last_status == until:
                if success_count < min_successes:
                    self.task.info_set("Repeat Successes", f"{success_count}/{min_successes}")
                    return BehaviorTreeStatus.FAILURE
                return BehaviorTreeStatus.SUCCESS
            if max_times > 0 and count >= max_times:
                return BehaviorTreeStatus.FAILURE
            if timeout_seconds > 0 and time.time() - start >= timeout_seconds:
                return BehaviorTreeStatus.FAILURE
            if interval:
                self.task.sleep(interval)

    def _timeout(self, node: dict) -> str:
        params = node.get("params") or {}
        timeout_seconds = float(params.get("seconds", params.get("timeout", 1)))
        interval = max(0, float(params.get("interval", 0.1)))
        child = self._single_child(node)
        start = time.time()
        last_status = BehaviorTreeStatus.FAILURE
        while time.time() - start <= timeout_seconds:
            last_status = self.tick(child)
            if last_status == BehaviorTreeStatus.SUCCESS:
                return last_status
            if interval:
                self.task.sleep(interval)
        return last_status if last_status == BehaviorTreeStatus.SUCCESS else BehaviorTreeStatus.FAILURE


class BehaviorTreeTask(BaseTask):
    def __init__(self, tree_path: str, tree_data: dict, registry: BehaviorTreeRegistry | None = None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tree_path = tree_path
        self.tree_data = tree_data
        self.tree_uid = tree_data.get("uid")
        self.name = tree_data.get("name") or os.path.splitext(os.path.basename(tree_path))[0]
        self.description = tree_data.get("description", "")
        self.visible = bool(tree_data.get("enabled", True))
        self.icon = FluentIcon.CODE
        self.registry = registry or default_behavior_tree_registry
        self.default_config = {}

    def load_config(self):
        safe_uid = str(self.tree_uid or os.path.splitext(os.path.basename(self.tree_path))[0]).replace("-", "_")
        self.config = Config(f"BehaviorTreeTask_{safe_uid}", self.default_config, validator=self.validate)

    def run(self):
        runner = BehaviorTreeRunner(self, self.tree_data, self.registry)
        status = runner.run()
        if status != BehaviorTreeStatus.SUCCESS:
            failure_name = f"{os.path.splitext(os.path.basename(self.tree_path))[0]}_failed"
            try:
                self.screenshot(failure_name, frame=self.frame, show_box=True)
                self.info_set("Last Screenshot", failure_name)
                failure_path = save_behavior_tree_frame(self, failure_name, self.frame)
                if failure_path:
                    self.info_set("Last Screenshot Path", failure_path)
            except Exception as e:
                logger.error(f"Failed to save behavior tree failure screenshot {failure_name}: {e}")
            raise RuntimeError(f"Behavior tree failed: {status}")
        return True


class BehaviorTreeLoader:
    def __init__(
            self,
            task_executor,
            app,
            scene=None,
            tree_folder: str | None = None,
            registry: BehaviorTreeRegistry | None = None,
    ):
        self.task_executor = task_executor
        self.app = app
        self.scene = scene
        self.tree_folder = tree_folder or os.path.join(os.getcwd(), "ok_tasks", "trees")
        self.registry = registry or default_behavior_tree_registry
        self.tasks_by_path: dict[str, BehaviorTreeTask] = {}
        self.errors: dict[str, str] = {}

    def refresh(self, emit=True) -> list[BehaviorTreeTask]:
        os.makedirs(self.tree_folder, exist_ok=True)
        discovered_paths = {
            os.path.normpath(os.path.join(self.tree_folder, name))
            for name in os.listdir(self.tree_folder)
            if name.lower().endswith(".json")
        }

        for path in list(self.tasks_by_path):
            if path not in discovered_paths:
                self.unload(path, emit=False)

        loaded = []
        for path in sorted(discovered_paths):
            task = self.load(path, emit=False)
            if task:
                loaded.append(task)

        if emit:
            communicate.task_list_updated.emit()
        return loaded

    def load(self, path: str, emit=True) -> BehaviorTreeTask | None:
        norm_path = os.path.normpath(path)
        try:
            with open(norm_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if ensure_tree_uid(data, repair_duplicates=False):
                self._write_tree(norm_path, data)
            validate_behavior_tree(data, self.registry)

            old_task = self.tasks_by_path.get(norm_path)
            if old_task:
                if old_task.tree_uid != data.get("uid"):
                    self.unload(norm_path, emit=False)
                    old_task = None
            if old_task:
                old_task.tree_data = data
                old_task.tree_uid = data.get("uid")
                old_task.name = data.get("name") or old_task.name
                old_task.description = data.get("description", "")
                old_task.visible = bool(data.get("enabled", True))
                communicate.task.emit(old_task)
                self.errors.pop(norm_path, None)
                return old_task

            task = BehaviorTreeTask(norm_path, data, self.registry, executor=self.task_executor, app=self.app)
            task.is_behavior_tree = True
            task.after_init(executor=self.task_executor, scene=self.scene)
            task.post_init()
            self.task_executor.onetime_tasks.append(task)
            self.tasks_by_path[norm_path] = task
            self.errors.pop(norm_path, None)
            communicate.task.emit(task)
            if emit:
                communicate.task_list_updated.emit()
            return task
        except Exception as e:
            if norm_path in self.tasks_by_path:
                self.unload(norm_path, emit=False)
                if emit:
                    communicate.task_list_updated.emit()
            self.errors[norm_path] = str(e)
            logger.error(f"Error loading behavior tree {norm_path}: {e}")
            return None

    def unload(self, path: str, emit=True):
        norm_path = os.path.normpath(path)
        task = self.tasks_by_path.pop(norm_path, None)
        if not task:
            return
        task.disable()
        if task in self.task_executor.onetime_tasks:
            self.task_executor.onetime_tasks.remove(task)
        if emit:
            communicate.task_list_updated.emit()

    def _write_tree(self, path: str, data: dict):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")


def ensure_tree_uid(data: dict, repair_duplicates=True):
    changed = False
    if not data.get("uid"):
        data["uid"] = str(uuid.uuid4())
        changed = True
    if "schemaVersion" not in data:
        data["schemaVersion"] = 1
        changed = True

    seen = set()

    def visit(node: dict):
        nonlocal changed
        uid = node.get("uid")
        if not uid or (repair_duplicates and uid in seen):
            node["uid"] = str(uuid.uuid4())
            changed = True
        seen.add(node["uid"])
        for child in node.get("children") or []:
            visit(child)

    if isinstance(data.get("root"), dict):
        visit(data["root"])
    return changed


def validate_behavior_tree(data: dict, registry: BehaviorTreeRegistry | None = None):
    registry = registry or default_behavior_tree_registry
    if not isinstance(data, dict):
        raise BehaviorTreeValidationError("Behavior tree JSON root must be an object")
    if data.get("schemaVersion") != 1:
        raise BehaviorTreeValidationError("Only behavior tree schemaVersion 1 is supported")
    if not data.get("name"):
        raise BehaviorTreeValidationError("Behavior tree requires name")
    if not isinstance(data.get("root"), dict):
        raise BehaviorTreeValidationError("Behavior tree requires root node")
    seen = set()

    def validate_node(node: dict):
        if not isinstance(node, dict):
            raise BehaviorTreeValidationError("Behavior tree node must be an object")
        uid = node.get("uid")
        if not uid:
            raise BehaviorTreeValidationError("Behavior tree node requires uid")
        if uid in seen:
            raise BehaviorTreeValidationError(f"Duplicate behavior tree node uid: {uid}")
        seen.add(uid)
        node_type = node.get("type")
        if node_type not in BehaviorTreeRunner.SUPPORTED_NODES:
            raise BehaviorTreeValidationError(f"Unsupported behavior tree node type: {node_type}")
        children = node.get("children") or []
        if node_type in BehaviorTreeRunner.COMPOSITE_NODES and not isinstance(children, list):
            raise BehaviorTreeValidationError(f"{node_type} children must be a list")
        if node_type in BehaviorTreeRunner.DECORATOR_NODES and len(children) != 1:
            raise BehaviorTreeValidationError(f"{node_type} requires exactly one child")
        if node_type in BehaviorTreeRunner.LEAF_NODES and children:
            raise BehaviorTreeValidationError(f"{node_type} cannot have children")
        params = node.get("params") or {}
        if node_type == "condition":
            registry.condition(params.get("condition") or params.get("name"))
        if node_type == "action":
            registry.action(params.get("action") or params.get("name"))
        for child in children:
            validate_node(child)

    validate_node(data["root"])


def create_default_behavior_tree(name="新行为树任务") -> dict:
    return {
        "schemaVersion": 1,
        "uid": str(uuid.uuid4()),
        "name": name,
        "description": "",
        "root": {
            "uid": str(uuid.uuid4()),
            "type": "sequence",
            "name": "根节点",
            "comment": "",
            "children": [
                {
                    "uid": str(uuid.uuid4()),
                    "type": "screenshot",
                    "name": "截图",
                    "comment": "",
                    "params": {
                        "name": "behavior_tree_start"
                    }
                }
            ]
        }
    }
