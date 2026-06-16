from dataclasses import dataclass

from ok.task.visual_flow_types import FLOW_TYPE_BEHAVIOR_TREE, VISUAL_FLOW_TYPE_KEY

VISUAL_FLOW_UID_KEY = "visual_flow_uid"
VISUAL_FLOW_PATH_KEY = "visual_flow_path"
VISUAL_FLOW_NODE_UID_KEY = "node_uid"
VISUAL_FLOW_NODE_TYPE_KEY = "node_type"
VISUAL_FLOW_STATUS_KEY = "status"
VISUAL_FLOW_STATUSES_KEY = "statuses"
VISUAL_FLOW_STACK_KEY = "visual_flow_stack"


@dataclass(frozen=True)
class VisualFlowExecutionFrame:
    flow_type: str
    path: str = ""
    uid: str = ""

    def as_dict(self):
        return {
            VISUAL_FLOW_TYPE_KEY: self.flow_type,
            VISUAL_FLOW_PATH_KEY: self.path,
            VISUAL_FLOW_UID_KEY: self.uid,
        }


class VisualFlowExecutionStack:
    """Execution-frame helper shared by behavior trees and flow charts."""

    def __init__(self, frames=None):
        if isinstance(frames, VisualFlowExecutionStack):
            frames = frames.frames
        self.frames = list(frames or [])

    def push(self, frame: VisualFlowExecutionFrame):
        if frame.path or frame.uid:
            self.frames.append(frame)

    def as_event_value(self):
        return [frame.as_dict() for frame in self.frames]


def visual_flow_type_for_data(data: dict, fallback=FLOW_TYPE_BEHAVIOR_TREE) -> str:
    if not isinstance(data, dict):
        return fallback
    return data.get(VISUAL_FLOW_TYPE_KEY) or fallback


def build_visual_flow_status_event(
        flow_data: dict,
        flow_path: str | None,
        node: dict,
        status: str,
        statuses: dict,
        message: str = "",
        result=None,
        stack: VisualFlowExecutionStack | None = None,
) -> dict:
    """Build a runtime status event with new fields and legacy compatibility."""
    flow_type = visual_flow_type_for_data(flow_data)
    flow_uid = flow_data.get("uid") if isinstance(flow_data, dict) else None
    node_uid = node.get("uid") or node.get("name") or "<unknown>"
    event = {
        VISUAL_FLOW_TYPE_KEY: flow_type,
        VISUAL_FLOW_UID_KEY: flow_uid,
        VISUAL_FLOW_PATH_KEY: flow_path,
        VISUAL_FLOW_NODE_UID_KEY: node_uid,
        VISUAL_FLOW_NODE_TYPE_KEY: node.get("type"),
        VISUAL_FLOW_STATUS_KEY: status,
        "message": message,
        "result": result,
        VISUAL_FLOW_STATUSES_KEY: dict(statuses),
    }
    if stack is not None:
        event[VISUAL_FLOW_STACK_KEY] = stack.as_event_value()

    # Compatibility with the original behavior-tree-named signal payload.
    event["tree_uid"] = flow_uid
    event["tree_path"] = flow_path
    return event
