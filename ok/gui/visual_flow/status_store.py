from ok.task.visual_flow_runtime import (
    VISUAL_FLOW_NODE_UID_KEY,
    VISUAL_FLOW_PATH_KEY,
    VISUAL_FLOW_STATUSES_KEY,
    VISUAL_FLOW_UID_KEY,
)


def event_flow_uid(event):
    return event.get(VISUAL_FLOW_UID_KEY) or event.get("tree_uid")


def event_flow_path(event):
    return event.get(VISUAL_FLOW_PATH_KEY) or event.get("tree_path")


def event_node_uid(event):
    return event.get(VISUAL_FLOW_NODE_UID_KEY)


class VisualFlowStatusStore:
    """Runtime status cache shared by visual flow editor adapters."""

    def __init__(self, path_key):
        self.path_key = path_key
        self.by_uid = {}
        self.by_path = {}

    def update(self, event):
        node_uid = event_node_uid(event)
        flow_uid = event_flow_uid(event)
        flow_path = event_flow_path(event)
        if not node_uid or (not flow_uid and not flow_path):
            return False
        if flow_uid:
            self._cache(self.by_uid, flow_uid, node_uid, event)
        path_key = self.path_key(flow_path)
        if path_key:
            self._cache(self.by_path, path_key, node_uid, event)
        return True

    def matches(self, event, current_uid, current_path):
        flow_uid = event_flow_uid(event)
        flow_path = event_flow_path(event)
        return bool(
            (flow_uid and flow_uid == current_uid)
            or (self.path_key(flow_path) == self.path_key(current_path))
        )

    def statuses_for(self, current_uid, current_path):
        statuses = dict(self.by_uid.get(current_uid) or {})
        statuses.update(self.by_path.get(self.path_key(current_path)) or {})
        return statuses

    @staticmethod
    def _cache(target, key, node_uid, event):
        statuses = event.get(VISUAL_FLOW_STATUSES_KEY) or {}
        if statuses and len(statuses) <= 1:
            target[key] = dict(statuses)
            return
        cached = target.setdefault(key, {})
        if statuses:
            cached.update(statuses)
        else:
            cached[node_uid] = event.get("status", "")
