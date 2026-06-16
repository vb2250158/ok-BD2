import json
import os

from ok.gui.Communicate import communicate


class VisualFlowJsonLoader:
    folder_attr = "flow_folder"

    def __init__(self, task_executor, app, scene=None, folder: str | None = None):
        self.task_executor = task_executor
        self.app = app
        self.scene = scene
        setattr(self, self.folder_attr, folder or os.path.join(os.getcwd(), "ok_tasks"))
        self.tasks_by_path = {}
        self.errors: dict[str, str] = {}

    @property
    def folder(self):
        return getattr(self, self.folder_attr)

    def refresh(self, emit=True):
        os.makedirs(self.folder, exist_ok=True)
        discovered_paths = self.discover_json_paths()
        for path in list(self.tasks_by_path):
            if path not in discovered_paths:
                self.unload(path, emit=False)
        loaded = []
        for path in sorted(discovered_paths):
            task = self.load(path, emit=False)
            if task:
                loaded.append(task)
        if emit:
            self.emit_task_list_updated()
        return loaded

    def discover_json_paths(self):
        return {
            os.path.normpath(os.path.join(self.folder, name))
            for name in os.listdir(self.folder)
            if name.lower().endswith(".json")
        }

    def load(self, path: str, emit=True):
        raise NotImplementedError

    def task_by_path(self, path: str):
        target_path = self.path_key(path)
        for task_path, task in self.tasks_by_path.items():
            if self.path_key(task_path) == target_path:
                return task
        return None

    def path_key(self, path: str) -> str:
        if not os.path.isabs(path):
            path = os.path.join(self.folder, path)
        return os.path.normcase(os.path.normpath(path))

    def unload(self, path: str, emit=True):
        norm_path = self.normalize_path(path)
        task = self.tasks_by_path.pop(norm_path, None)
        if not task:
            return
        task.disable()
        if task in self.task_executor.onetime_tasks:
            self.task_executor.onetime_tasks.remove(task)
        if emit:
            self.emit_task_list_updated()

    def read_json(self, path: str):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def write_json(self, path: str, data: dict):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")

    def normalize_path(self, path: str):
        return os.path.normpath(path)

    def emit_task(self, task):
        communicate.task.emit(task)

    def emit_task_list_updated(self):
        communicate.task_list_updated.emit()

    def register_task(self, path: str, task, emit=True):
        self.task_executor.onetime_tasks.append(task)
        self.tasks_by_path[path] = task
        return self.accept_task(path, task, emit=emit)

    def accept_task(self, path: str, task, emit=False):
        self.errors.pop(path, None)
        self.emit_task(task)
        if emit:
            self.emit_task_list_updated()
        return task

    def unload_failed_task(self, path: str, emit=True):
        if path in self.tasks_by_path:
            self.unload(path, emit=False)
            if emit:
                self.emit_task_list_updated()
