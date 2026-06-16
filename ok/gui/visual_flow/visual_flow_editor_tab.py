from qfluentwidgets import FluentIcon

from ok import og
from ok.gui.Communicate import communicate
from ok.gui.common.OKIcon import OKIcon
from ok.gui.widget.ActionToolbar import create_action_button, create_action_toolbar
from ok.gui.widget.Tab import Tab
from ok.gui.visual_flow.visual_flow_property_panel import vf_tr


class VisualFlowEditorTab(Tab):
    """Base editor tab for visual-flow-backed runnable tasks."""

    def __init__(self):
        super().__init__()
        self.init_visual_flow_toolbar()

    def init_visual_flow_toolbar(self):
        self.new_button = create_action_button(FluentIcon.ADD, vf_tr("New"))
        self.copy_button = create_action_button(FluentIcon.COPY, vf_tr("Copy"))
        self.delete_button = create_action_button(FluentIcon.DELETE, vf_tr("Delete"))
        self.save_button = create_action_button(FluentIcon.SAVE, vf_tr("Save"))
        self.refresh_button = create_action_button(FluentIcon.SYNC, vf_tr("Refresh"))
        self.run_button = create_action_button(FluentIcon.PLAY, vf_tr("Run Selected Task"))
        self.stop_button = create_action_button(OKIcon.STOP, vf_tr("Stop Task"), enabled=False)
        self.toolbar = create_action_toolbar([
            self.new_button,
            self.copy_button,
            self.delete_button,
            self.save_button,
            self.refresh_button,
            self.run_button,
            self.stop_button,
        ])
        self.addLayout(self.toolbar)

        self.new_button.clicked.connect(self.create_visual_flow)
        self.copy_button.clicked.connect(self.copy_visual_flow)
        self.delete_button.clicked.connect(self.delete_visual_flow)
        self.save_button.clicked.connect(self.save_visual_flow)
        self.refresh_button.clicked.connect(self.refresh_visual_flows)
        self.run_button.clicked.connect(self.run_selected_task)
        self.stop_button.clicked.connect(self.stop_running_task)
        communicate.task.connect(self.on_task_changed)
        communicate.task_done.connect(self.on_task_changed)

    def create_visual_flow(self):
        raise NotImplementedError

    def copy_visual_flow(self):
        raise NotImplementedError

    def delete_visual_flow(self):
        raise NotImplementedError

    def save_visual_flow(self):
        raise NotImplementedError

    def refresh_visual_flows(self):
        raise NotImplementedError

    def current_visual_flow_task(self):
        return None

    def run_selected_task(self):
        task = self.current_visual_flow_task()
        if not task:
            return
        if not self.save_visual_flow():
            return
        task = self.current_visual_flow_task()
        if task:
            og.app.start_controller.start(task)
            self.update_run_buttons(task)

    def stop_running_task(self):
        task = self.current_visual_flow_task()
        current_task = getattr(og.executor, "current_task", None)
        if task and hasattr(og.executor, "cancel_onetime_task"):
            og.executor.cancel_onetime_task(task)
        elif current_task is task and hasattr(og.executor, "stop_current_task"):
            og.executor.stop_current_task()
        elif task and hasattr(task, "disable"):
            task.disable()
        self.update_run_buttons(task)

    def on_task_changed(self, task):
        current = self.current_visual_flow_task()
        if task is None or task is current:
            self.update_run_buttons(current)

    def update_run_buttons(self, task=None):
        task = task or self.current_visual_flow_task()
        running = bool(task and task.running)
        queued = bool(task and task.enabled and not task.running)
        self.stop_button.setEnabled(running or queued)
        self.run_button.setEnabled(not running)
        self.set_editor_enabled(not (running or queued))

    def is_current_visual_flow_busy(self):
        task = self.current_visual_flow_task()
        return bool(task and (task.running or task.enabled))

    def set_editor_enabled(self, enabled):
        for widget in [
            self.new_button,
            self.copy_button,
            self.delete_button,
            self.save_button,
        ]:
            widget.setEnabled(enabled)
