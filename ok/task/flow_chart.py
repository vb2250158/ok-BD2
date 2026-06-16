import copy
import json
import os

from qfluentwidgets import FluentIcon

from ok.task.behavior_tree import (
    BehaviorTreeContext,
    BehaviorTreeRegistry,
    BehaviorTreeRunner,
    BehaviorTreeStatus,
    BehaviorTreeValidationError,
    VISIBLE_IN_TASK_LIST_KEY,
    default_behavior_tree_registry,
)
from ok.task.task import BaseTask
from ok.task.visual_flow_loader import VisualFlowJsonLoader
from ok.task.visual_flow_types import FLOW_TYPE_FLOW_CHART, VISUAL_FLOW_TYPE_KEY
from ok.task.visual_flow_runtime import VisualFlowExecutionFrame, VisualFlowExecutionStack
from ok.util.logger import Logger


logger = Logger.get_logger(__name__)

class FlowChartValidationError(ValueError):
    pass


def flow_chart_visible_in_task_list(flow_data: dict) -> bool:
    return bool(flow_data.get("enabled", True)) and bool(flow_data.get(VISIBLE_IN_TASK_LIST_KEY, True))


def validate_flow_chart(flow_data: dict):
    if not isinstance(flow_data, dict):
        raise FlowChartValidationError("Flow chart data must be a dict")
    if flow_data.get(VISUAL_FLOW_TYPE_KEY) != FLOW_TYPE_FLOW_CHART:
        raise FlowChartValidationError(f"Flow chart requires {VISUAL_FLOW_TYPE_KEY}={FLOW_TYPE_FLOW_CHART}")
    if not isinstance(flow_data.get("nodes"), list):
        raise FlowChartValidationError("Flow chart requires nodes list")
    if not isinstance(flow_data.get("edges", []), list):
        raise FlowChartValidationError("Flow chart edges must be a list")
    node_uids = set()
    for node in flow_data.get("nodes") or []:
        if not isinstance(node, dict):
            raise FlowChartValidationError("Flow chart node must be a dict")
        uid = node.get("uid")
        if not uid:
            raise FlowChartValidationError("Flow chart node requires uid")
        if uid in node_uids:
            raise FlowChartValidationError(f"Duplicate flow chart node uid: {uid}")
        node_uids.add(uid)
    for edge in flow_data.get("edges") or []:
        if not isinstance(edge, dict):
            raise FlowChartValidationError("Flow chart edge must be a dict")
        source = edge.get("from")
        target = edge.get("to")
        if source not in node_uids:
            raise FlowChartValidationError(f"Flow chart edge references unknown source: {source}")
        if target not in node_uids:
            raise FlowChartValidationError(f"Flow chart edge references unknown target: {target}")


class FlowChartRunner:
    START_NODE_TYPES = {"start", "begin", "entry"}
    TERMINAL_NODE_TYPES = {"end", "finish", "final", "stop", "exit", "terminal"}

    def __init__(
            self,
            task: BaseTask,
            flow_data: dict,
            registry: BehaviorTreeRegistry | None = None,
            behavior_tree_resolver=None,
            flow_chart_resolver=None,
            blackboard: dict | None = None,
            flow_stack: list[str] | None = None,
            current_flow_path: str | None = None,
            runtime_guards: list | None = None,
            execution_stack: VisualFlowExecutionStack | None = None,
    ):
        self.task = task
        self.flow_data = flow_data
        self.registry = registry or default_behavior_tree_registry
        self.behavior_tree_resolver = behavior_tree_resolver or getattr(task, "behavior_tree_loader", None)
        self.flow_chart_resolver = flow_chart_resolver or getattr(task, "flow_chart_loader", None)
        self.current_flow_path = current_flow_path or getattr(task, "flow_path", None)
        self.flow_stack = list(flow_stack or [])
        current_flow_key = self._flow_path_key(self.current_flow_path)
        if current_flow_key and current_flow_key not in self.flow_stack:
            self.flow_stack.append(current_flow_key)
        self.execution_stack = VisualFlowExecutionStack(execution_stack)
        self.execution_stack.push(VisualFlowExecutionFrame(
            FLOW_TYPE_FLOW_CHART,
            self.current_flow_path or "",
            flow_data.get("uid", ""),
        ))
        self.context = BehaviorTreeContext(
            task=task,
            tree=flow_data,
            blackboard=blackboard if blackboard is not None else copy.deepcopy(flow_data.get("blackboard") or {}),
            tree_path=self.current_flow_path,
            execution_stack=self.execution_stack,
        )
        metadata = flow_data.get("metadata") or {}
        self.max_node_visits = int(metadata.get("maxNodeVisits") or 120)
        self.node_visit_counts = {}
        self.nodes_by_uid = {
            node.get("uid"): node
            for node in flow_data.get("nodes") or []
            if isinstance(node, dict) and node.get("uid")
        }
        self.outgoing_by_uid = {}
        for edge in flow_data.get("edges") or []:
            self.outgoing_by_uid.setdefault(edge.get("from"), []).append(edge.get("to"))
        self.runtime_guards = list(metadata.get("runtimeGuards") or runtime_guards or [])

    def run(self) -> str:
        validate_flow_chart(self.flow_data)
        self.task.info_set("Flow Chart", self.flow_data.get("name", ""))
        starts = self.start_uids()
        if not starts:
            return BehaviorTreeStatus.SUCCESS
        for uid in starts:
            status = self.run_from_uid(uid, [])
            if status not in {BehaviorTreeStatus.SUCCESS, BehaviorTreeStatus.SKIPPED}:
                self.task.info_set("Flow Chart Result", status)
                return status
        self.task.info_set("Flow Chart Result", BehaviorTreeStatus.SUCCESS)
        return BehaviorTreeStatus.SUCCESS

    def start_uids(self) -> list[str]:
        incoming = {edge.get("to") for edge in self.flow_data.get("edges") or [] if edge.get("to")}
        starts = [
            node.get("uid")
            for node in self.flow_data.get("nodes") or []
            if node.get("uid") and node.get("uid") not in incoming
        ]
        if starts:
            return starts
        for node in self.flow_data.get("nodes") or []:
            if node.get("uid"):
                return [node.get("uid")]
        return []

    def run_from_uid(self, uid: str, stack: list[str]) -> str:
        node = self.nodes_by_uid.get(uid)
        if node is None:
            raise FlowChartValidationError(f"Unknown flow chart node: {uid}")
        self.node_visit_counts[uid] = self.node_visit_counts.get(uid, 0) + 1
        if self.node_visit_counts[uid] > self.max_node_visits:
            raise FlowChartValidationError(f"Flow chart node visit limit exceeded: {uid}")
        next_stack = stack + [uid]
        if node.get("type") == "flow_choice":
            return self.run_choice(node, next_stack)
        status = self.tick(node)
        if self.normalized_node_type(node) in self.TERMINAL_NODE_TYPES:
            return BehaviorTreeStatus.SUCCESS if status == BehaviorTreeStatus.SKIPPED else status
        target_uids = self.outgoing_by_uid.get(uid, [])
        if not target_uids:
            return status
        for target_uid in target_uids:
            child_status = self.run_from_uid(target_uid, next_stack)
            if child_status not in {BehaviorTreeStatus.SUCCESS, BehaviorTreeStatus.SKIPPED}:
                return child_status
        return BehaviorTreeStatus.SUCCESS

    def tick(self, node: dict) -> str:
        if not node.get("enabled", True):
            self.context.set_status(node, BehaviorTreeStatus.SKIPPED)
            return BehaviorTreeStatus.SKIPPED
        guard_status = self.run_runtime_guards(node)
        if guard_status not in {BehaviorTreeStatus.SUCCESS, BehaviorTreeStatus.SKIPPED}:
            return guard_status
        self.context.set_status(node, BehaviorTreeStatus.RUNNING)
        try:
            node_type = self.normalized_node_type(node)
            if node_type == "condition":
                status = self.condition(node)
            elif node_type == "action":
                status = self.action(node)
            elif node_type == "wait":
                status = self.call_action("wait", node)
            elif node_type == "screenshot":
                status = self.call_action("screenshot", node)
            elif node_type in {"subtree", "run_behavior_tree"}:
                status = self.run_behavior_tree(node)
            elif node_type in {"subflow", "run_flow_chart"}:
                status = self.run_flow_chart(node)
            elif node_type in self.START_NODE_TYPES or node_type in self.TERMINAL_NODE_TYPES:
                status = BehaviorTreeStatus.SUCCESS
            else:
                raise FlowChartValidationError(f"Unsupported flow chart node type: {node.get('type')}")
        except Exception as exc:
            self.context.set_status(node, BehaviorTreeStatus.ERROR, str(exc))
            raise
        self.context.set_status(node, status, result=status)
        return status

    @staticmethod
    def normalized_node_type(node: dict) -> str:
        return str(node.get("type") or "").strip().lower()

    def run_runtime_guards(self, node: dict) -> str:
        if not self.runtime_guards:
            return BehaviorTreeStatus.SUCCESS
        if node.get("type") in {"screenshot", "wait"}:
            return BehaviorTreeStatus.SUCCESS
        node_flow_path = (node.get("params") or {}).get("flow_path") or (node.get("params") or {}).get("path")
        node_flow_key = self._flow_path_key(node_flow_path)
        for guard in self.runtime_guards:
            if isinstance(guard, dict):
                run_before = guard.get("runBefore") or guard.get("run_before")
                if run_before:
                    if isinstance(run_before, str):
                        run_before = [run_before]
                    if node.get("type") not in set(run_before):
                        continue
            flow_path = guard.get("flow_path") or guard.get("path") if isinstance(guard, dict) else str(guard)
            if not flow_path:
                continue
            flow_key = self._flow_path_key(flow_path)
            if flow_key in self.flow_stack or flow_key == node_flow_key:
                continue
            flow_task = self.resolve_flow_chart_task(flow_path)
            if flow_task is None:
                raise FlowChartValidationError(f"Unknown runtime guard flow path: {flow_path}")
            runner = FlowChartRunner(
                self.task,
                copy.deepcopy(flow_task.flow_data),
                self.registry,
                behavior_tree_resolver=self.behavior_tree_resolver,
                flow_chart_resolver=self.flow_chart_resolver,
                blackboard=self.context.blackboard,
                flow_stack=self.flow_stack,
                current_flow_path=getattr(flow_task, "flow_path", flow_path),
                runtime_guards=[],
                execution_stack=self.execution_stack,
            )
            self.task.info_set("Runtime Guard", getattr(flow_task, "name", flow_path))
            status = runner.run()
            if status not in {BehaviorTreeStatus.SUCCESS, BehaviorTreeStatus.SKIPPED}:
                return status
        return BehaviorTreeStatus.SUCCESS

    def condition(self, node: dict) -> str:
        params = node.get("params") or {}
        name = params.get("condition") or params.get("name")
        if not name:
            raise FlowChartValidationError("condition node requires params.condition")
        ok = self.registry.condition(name)(self.context, params)
        return BehaviorTreeStatus.SUCCESS if ok else BehaviorTreeStatus.FAILURE

    def action(self, node: dict) -> str:
        params = node.get("params") or {}
        name = params.get("action") or params.get("name")
        if not name:
            raise FlowChartValidationError("action node requires params.action")
        return self.call_action(name, node)

    def call_action(self, name: str, node: dict) -> str:
        ok = self.registry.action(name)(self.context, node.get("params") or {})
        return BehaviorTreeStatus.SUCCESS if ok is not False else BehaviorTreeStatus.FAILURE

    def run_choice(self, node: dict, stack: list[str]) -> str:
        if not node.get("enabled", True):
            self.context.set_status(node, BehaviorTreeStatus.SKIPPED)
            return BehaviorTreeStatus.SKIPPED
        guard_status = self.run_runtime_guards(node)
        if guard_status not in {BehaviorTreeStatus.SUCCESS, BehaviorTreeStatus.SKIPPED}:
            return guard_status
        self.context.set_status(node, BehaviorTreeStatus.RUNNING)
        for branch in node.get("branches") or []:
            if self.branch_matches(branch):
                target_uid = branch.get("to")
                self.context.set_status(node, BehaviorTreeStatus.SUCCESS, result=target_uid)
                if not target_uid:
                    return BehaviorTreeStatus.SUCCESS
                return self.run_from_uid(target_uid, stack)
        self.context.set_status(node, BehaviorTreeStatus.FAILURE, "No branch matched")
        return BehaviorTreeStatus.FAILURE

    def branch_matches(self, branch: dict) -> bool:
        condition_name = branch.get("condition")
        if not condition_name:
            return True
        if condition_name == "flow_config_enabled":
            key = branch.get("key") or branch.get("config_key") or branch.get("name")
            if not key:
                raise FlowChartValidationError("flow_config_enabled requires key")
            config = getattr(self.task, "config", None)
            default = bool(branch.get("default", False))
            value = config.get(key, default) if config is not None else default
            return bool(value)
        params = dict(branch)
        params["condition"] = condition_name
        return bool(self.registry.condition(condition_name)(self.context, params))

    def run_behavior_tree(self, node: dict) -> str:
        params = node.get("params") or {}
        tree_path = params.get("tree_path") or params.get("path")
        if not tree_path:
            raise FlowChartValidationError("run_behavior_tree node requires params.tree_path")
        tree_task = self.resolve_behavior_tree_task(tree_path)
        if tree_task is None:
            raise FlowChartValidationError(f"Unknown behavior tree path: {tree_path}")
        runner = BehaviorTreeRunner(
            self.task,
            copy.deepcopy(tree_task.tree_data),
            self.registry,
            subtree_resolver=self.behavior_tree_resolver,
            flow_chart_resolver=self.flow_chart_resolver,
            blackboard=self.context.blackboard,
            current_tree_path=getattr(tree_task, "tree_path", tree_path),
            execution_stack=self.execution_stack,
        )
        self.task.info_set("Behavior Subtree", getattr(tree_task, "name", tree_path))
        return runner.run()

    def run_flow_chart(self, node: dict) -> str:
        params = node.get("params") or {}
        flow_path = params.get("flow_path") or params.get("path")
        if not flow_path:
            raise FlowChartValidationError("run_flow_chart node requires params.flow_path")
        flow_key = self._flow_path_key(flow_path)
        if flow_key in self.flow_stack:
            raise FlowChartValidationError(f"Recursive flow chart reference: {flow_path}")
        flow_task = self.resolve_flow_chart_task(flow_path)
        if flow_task is None:
            raise FlowChartValidationError(f"Unknown flow chart path: {flow_path}")
        runner = FlowChartRunner(
            self.task,
            copy.deepcopy(flow_task.flow_data),
            self.registry,
            behavior_tree_resolver=self.behavior_tree_resolver,
            flow_chart_resolver=self.flow_chart_resolver,
            blackboard=self.context.blackboard,
            flow_stack=self.flow_stack,
            current_flow_path=getattr(flow_task, "flow_path", flow_path),
            runtime_guards=self.runtime_guards,
            execution_stack=self.execution_stack,
        )
        self.task.info_set("Subflow", getattr(flow_task, "name", flow_path))
        return runner.run()

    def resolve_behavior_tree_task(self, tree_path: str):
        resolver = self.behavior_tree_resolver
        if resolver is None:
            return None
        if callable(resolver):
            return resolver(tree_path)
        if hasattr(resolver, "task_by_path"):
            return resolver.task_by_path(tree_path)
        return None

    def resolve_flow_chart_task(self, flow_path: str):
        resolver = self.flow_chart_resolver
        if resolver is None:
            return None
        if callable(resolver):
            return resolver(flow_path)
        if hasattr(resolver, "task_by_path"):
            return resolver.task_by_path(flow_path)
        return None

    def _flow_path_key(self, flow_path: str | None) -> str:
        if not flow_path:
            return ""
        resolver = self.flow_chart_resolver
        if resolver is not None and hasattr(resolver, "flow_path_key"):
            return resolver.flow_path_key(flow_path)
        return os.path.normcase(os.path.normpath(flow_path))


class FlowChartTask(BaseTask):
    def __init__(self, flow_path: str, flow_data: dict, registry: BehaviorTreeRegistry | None = None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.flow_path = flow_path
        self.flow_data = flow_data
        self.flow_uid = flow_data.get("uid")
        self.name = flow_data.get("name") or os.path.splitext(os.path.basename(flow_path))[0]
        self.description = flow_data.get("description", "")
        self.visible = flow_chart_visible_in_task_list(flow_data)
        self.icon = FluentIcon.CODE
        self.registry = registry or default_behavior_tree_registry
        self.behavior_tree_loader = None
        self.flow_chart_loader = None
        self.flow_config_options = {}
        self.refresh_flow_chart_task_config()

    def load_config(self):
        self.refresh_flow_chart_task_config()
        self.config = FlowChartJsonConfig(self)

    def refresh_flow_chart_task_config(self):
        self.flow_config_options = {}
        defaults = {}
        descriptions = {}
        for option in (self.flow_data.get("metadata") or {}).get("configOptions") or []:
            key = option.get("key")
            if not key:
                continue
            self.flow_config_options[key] = option
            node = self.node_by_uid(option.get("node_uid"))
            default = option.get("default")
            if default is None and node is not None:
                default = bool(node.get("enabled", True))
            defaults[key] = bool(default)
            descriptions[key] = option.get("description") or option.get("note") or ""
        self.default_config = defaults
        self.config_description = descriptions
        self.config_type = {}

    def node_by_uid(self, uid):
        if not uid:
            return None
        for node in self.flow_data.get("nodes") or []:
            if node.get("uid") == uid:
                return node
        return None

    def write_flow_json(self):
        if not self.flow_path:
            return
        with open(self.flow_path, "w", encoding="utf-8") as f:
            json.dump(self.flow_data, f, ensure_ascii=False, indent=2)
            f.write("\n")

    def run(self):
        runner = FlowChartRunner(
            self,
            self.flow_data,
            self.registry,
            behavior_tree_resolver=self.behavior_tree_loader,
            flow_chart_resolver=self.flow_chart_loader,
            current_flow_path=self.flow_path,
        )
        status = runner.run()
        if status != BehaviorTreeStatus.SUCCESS:
            raise RuntimeError(f"Flow chart failed: {status}")
        return True

    def run_from_config_button(self):
        from ok import og
        og.app.start_controller.start(self)


class FlowChartJsonConfig(dict):
    def __init__(self, task: FlowChartTask):
        self.task = task
        self.config_file = task.flow_path
        super().__init__(self._current_values())
        self.default = dict(task.default_config)

    def _current_values(self):
        metadata = self.task.flow_data.setdefault("metadata", {})
        values = metadata.get("configValues") or {}
        result = {}
        for key, default in self.task.default_config.items():
            if key in values:
                result[key] = bool(values[key])
                continue
            option = self.task.flow_config_options.get(key) or {}
            node = self.task.node_by_uid(option.get("node_uid"))
            result[key] = bool(node.get("enabled", True)) if node else bool(default)
        return result

    def has_user_config(self):
        return bool(self.task.default_config)

    def get_default(self, key):
        return self.default.get(key)

    def reset_to_default(self):
        for key, value in self.default.items():
            self[key] = value

    def save_file(self):
        self.task.write_flow_json()

    def __setitem__(self, key, value):
        bool_value = bool(value)
        metadata = self.task.flow_data.setdefault("metadata", {})
        metadata.setdefault("configValues", {})[key] = bool_value
        option = self.task.flow_config_options.get(key) or {}
        node = self.task.node_by_uid(option.get("node_uid"))
        if node is not None:
            if bool_value:
                node.pop("enabled", None)
            else:
                node["enabled"] = False
        self.task.write_flow_json()
        super().__setitem__(key, bool_value)


class FlowChartLoader(VisualFlowJsonLoader):
    folder_attr = "flow_folder"

    def __init__(
            self,
            task_executor,
            app,
            scene=None,
            flow_folder: str | None = None,
            registry: BehaviorTreeRegistry | None = None,
            behavior_tree_resolver=None,
    ):
        super().__init__(
            task_executor,
            app,
            scene,
            folder=flow_folder or os.path.join(os.getcwd(), "ok_tasks", "flows"),
        )
        self.registry = registry or default_behavior_tree_registry
        self.behavior_tree_resolver = behavior_tree_resolver

    def load(self, path: str, emit=True) -> FlowChartTask | None:
        norm_path = self.normalize_path(path)
        try:
            data = self.read_json(norm_path)
            validate_flow_chart(data)
            old_task = self.tasks_by_path.get(norm_path)
            if old_task:
                old_task.flow_data = data
                old_task.flow_uid = data.get("uid")
                old_task.name = data.get("name") or old_task.name
                old_task.description = data.get("description", "")
                old_task.visible = flow_chart_visible_in_task_list(data)
                old_task.behavior_tree_loader = self.behavior_tree_resolver
                old_task.flow_chart_loader = self
                old_task.refresh_flow_chart_task_config()
                old_task.load_config()
                return self.accept_task(norm_path, old_task)

            task = FlowChartTask(norm_path, data, self.registry, executor=self.task_executor, app=self.app)
            task.behavior_tree_loader = self.behavior_tree_resolver
            task.flow_chart_loader = self
            task.is_flow_chart = True
            task.after_init(executor=self.task_executor, scene=self.scene)
            task.post_init()
            return self.register_task(norm_path, task, emit=emit)
        except Exception as exc:
            self.unload_failed_task(norm_path, emit=emit)
            self.errors[norm_path] = str(exc)
            logger.error(f"Error loading flow chart {norm_path}: {exc}")
            return None

    def task_by_path(self, flow_path: str) -> FlowChartTask | None:
        return super().task_by_path(flow_path)

    def flow_path_key(self, flow_path: str) -> str:
        return self.path_key(flow_path)
