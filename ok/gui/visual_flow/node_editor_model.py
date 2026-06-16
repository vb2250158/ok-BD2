from ok.gui.visual_flow.node_editor_widgets import (
    create_visual_node_param_widget,
    read_visual_node_param_widget,
)
from ok.task.behavior_tree import BehaviorTreeParamSpec, behavior_tree_node_param_specs
from ok.task.visual_flow_types import FLOW_TYPE_BEHAVIOR_TREE, FLOW_TYPE_FLOW_CHART


def raw_node_dict(node):
    return node.to_dict() if hasattr(node, "to_dict") else node


def flow_chart_param_specs_for_node(node, registry=None):
    node_type = node.get("type")
    if node_type == "run_behavior_tree":
        return [BehaviorTreeParamSpec("tree_path", FLOW_TYPE_BEHAVIOR_TREE, "Behavior Tree", "", True)]
    if node_type == "subflow":
        return [BehaviorTreeParamSpec("flow_path", FLOW_TYPE_FLOW_CHART, "Flow Chart", "", True)]
    return behavior_tree_node_param_specs(node, registry)


class VisualNodeParamEditorModel:
    """Shared parameter editing logic for visual flow nodes.

    Tabs own the surrounding UI and node persistence. This Module owns the
    repeated Interface between node data, param specs, choices, widgets, and
    params write-back.
    """

    def __init__(
            self,
            owner,
            choices_for_spec,
            add_param_row,
            clear_param_rows,
            changed_callback,
            choice_changed_callback=None,
            param_property_name="visual_flow_param_name",
            spec_resolver=behavior_tree_node_param_specs,
            set_params_visible=None,
    ):
        self.owner = owner
        self.choices_for_spec = choices_for_spec
        self.add_param_row = add_param_row
        self.clear_param_rows = clear_param_rows
        self.changed_callback = changed_callback
        self.choice_changed_callback = choice_changed_callback
        self.param_property_name = param_property_name
        self.spec_resolver = spec_resolver
        self.set_params_visible = set_params_visible
        self.param_widgets = {}
        self.param_order = []

    def rebuild(self, node, registry=None):
        self.clear()
        raw_node = raw_node_dict(node)
        params = raw_node.setdefault("params", {})
        for spec in self.param_specs(raw_node, registry):
            choices = self.widget_choices(spec)
            widget = create_visual_node_param_widget(
                self.owner,
                spec,
                params.get(spec.name, spec.default),
                choices,
                self.changed_callback,
                self.choice_changed_callback,
                self.param_property_name,
            )
            self.param_widgets[spec.name] = (spec, widget)
            self.param_order.append(spec.name)
            self.add_param_row(spec.label or spec.name, widget)
        self.update_visibility()
        return self.param_widgets

    def clear(self):
        self.param_widgets = {}
        self.param_order = []
        self.clear_param_rows()
        self.update_visibility()

    def param_specs(self, raw_node, registry=None):
        return list(self.spec_resolver(raw_node, registry))

    def widget_choices(self, spec):
        if spec.value_type == "template_list":
            return self.choices_for_spec(BehaviorTreeParamSpec(spec.name, "template"))
        return self.choices_for_spec(spec)

    def write_params(self, params, notify_error):
        for name, (spec, widget) in self.param_widgets.items():
            try:
                value = read_visual_node_param_widget(widget)
            except Exception as exc:
                notify_error(f"{name}: {exc}")
                continue
            if value in (None, "") and not spec.required:
                params.pop(name, None)
            else:
                params[name] = value

    def write_to_node(self, node, notify_error):
        raw_node = raw_node_dict(node)
        params = raw_node.setdefault("params", {})
        self.write_params(params, notify_error)
        return params

    def param_name_from_sender(self, sender):
        return sender.property(self.param_property_name) if sender else ""

    def widget_for(self, name):
        entry = self.param_widgets.get(name)
        return entry[1] if entry else None

    def spec_for(self, name):
        entry = self.param_widgets.get(name)
        return entry[0] if entry else None

    def widgets(self):
        return [self.param_widgets[name][1] for name in self.param_order if name in self.param_widgets]

    def names(self):
        return list(self.param_order)

    def set_widgets_enabled(self, enabled):
        for widget in self.widgets():
            widget.setEnabled(enabled)

    def update_visibility(self):
        if self.set_params_visible is not None:
            self.set_params_visible(bool(self.param_widgets))
