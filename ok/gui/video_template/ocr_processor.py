import math
import os

import cv2

from ok import og
from ok.gui.video_template.store import (
    ANNOTATION_STATUS_CONFIRMED,
    FRAME_STATUS_CONFIRMED,
    FRAME_STATUS_OCR_DONE,
    VideoTemplatePackage,
)


class OcrCancelled(Exception):
    pass


class VideoTemplateOcrProcessor:
    """Turns recording facts into OCR keyframe material."""

    def __init__(self, package: VideoTemplatePackage):
        self.package = package

    def process_all_operation_frames(self, progress=None):
        events = self.package.load_events()
        meta = self.package.load_meta()
        specs = build_operation_frame_specs(events, float(meta.get("duration_seconds", 0) or 0))
        return self._process_specs(specs, progress=progress)

    def process_current_frame(self, seconds, progress=None):
        spec = {
            "id": f"manual_{int(seconds * 1000)}",
            "time": seconds,
            "kind": "manual",
            "source_event_id": None,
            "source_stage": "manual",
            "operation_points": [],
        }
        return self._process_specs([spec], progress=progress)

    def _process_specs(self, specs, progress=None):
        frames = self.package.load_ocr_frames()
        by_id = {frame.get("id"): frame for frame in frames}
        processed = []
        for index, spec in enumerate(specs):
            if progress:
                progress(index, len(specs), f"OCR {index + 1}/{len(specs)}")
            frame = self._read_frame_at(spec["time"])
            if frame is None:
                continue
            frame_id = unique_frame_id(spec["id"], by_id)
            image_file = self._write_keyframe(frame_id, frame)
            ocr_boxes = run_ocr(frame)
            item = {
                "id": frame_id,
                "time": spec["time"],
                "kind": spec["kind"],
                "source_event_id": spec.get("source_event_id"),
                "source_stage": spec.get("source_stage"),
                "image_file": image_file,
                "status": FRAME_STATUS_OCR_DONE,
                "ocr_boxes": enrich_ocr_boxes(ocr_boxes, spec.get("operation_points") or [], frame.shape[1],
                                              frame.shape[0]),
                "ocr_text": "\n".join(box.get("text", "") for box in ocr_boxes if box.get("text")),
                "candidate_context": build_candidate_context(ocr_boxes, spec),
            }
            frames.append(item)
            by_id[item["id"]] = item
            processed.append(item)
        if progress:
            progress(len(specs), len(specs), "OCR 完成")
        self.package.save_ocr_frames(frames)
        return processed

    def _read_frame_at(self, seconds):
        cap = cv2.VideoCapture(self.package.recording_path)
        try:
            if not cap.isOpened():
                return None
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0, seconds) * 1000)
            ok, frame = cap.read()
            if ok:
                return frame
            return None
        finally:
            cap.release()

    def _write_keyframe(self, frame_id, frame):
        os.makedirs(self.package.keyframes_folder, exist_ok=True)
        filename = f"{frame_id}.png"
        path = os.path.join(self.package.keyframes_folder, filename)
        cv2.imwrite(path, frame)
        return os.path.relpath(path, self.package.folder).replace("\\", "/")


def build_operation_frame_specs(events, duration):
    specs = []
    for event in events:
        event_id = event.get("id")
        event_type = event.get("type")
        if event_type == "click":
            points = [{"x": event.get("x"), "y": event.get("y"), "role": "click"}]
            specs.extend([
                frame_spec(event_id, "click_before", "click", event.get("time", 0) - 0.12, duration, points),
                frame_spec(event_id, "click_after", "click", event.get("time", 0) + 0.20, duration, points),
            ])
        elif event_type == "drag":
            start = float(event.get("time", 0) or 0)
            end = float(event.get("end_time", start) or start)
            points = [
                {"x": event.get("from_x"), "y": event.get("from_y"), "role": "drag_start"},
                {"x": event.get("to_x"), "y": event.get("to_y"), "role": "drag_target"},
            ]
            specs.extend([
                frame_spec(event_id, "drag_before", "drag", start - 0.12, duration, points),
                frame_spec(event_id, "drag_mid", "drag", start + (end - start) * 0.5, duration, points),
                frame_spec(event_id, "drag_release_before", "drag", end - 0.08, duration, points),
                frame_spec(event_id, "drag_after", "drag", end + 0.20, duration, points),
            ])
            for index, path_point in enumerate(sample_drag_path_points(event.get("path") or []), start=1):
                path_points = points + [{
                    "x": path_point.get("x"),
                    "y": path_point.get("y"),
                    "role": "drag_path",
                }]
                specs.append(frame_spec(
                    event_id,
                    f"drag_path_{index}",
                    "drag",
                    path_point.get("time", start),
                    duration,
                    path_points,
                ))
    return specs


def sample_drag_path_points(path, max_points=4):
    if len(path) <= 2:
        return []
    middle_points = path[1:-1]
    if len(middle_points) <= max_points:
        return middle_points
    result = []
    for index in range(max_points):
        source_index = round(index * (len(middle_points) - 1) / max(1, max_points - 1))
        result.append(middle_points[source_index])
    return result


def frame_spec(event_id, stage, kind, seconds, duration, points):
    return {
        "id": f"{event_id}_{stage}",
        "time": clamp(seconds, 0, duration),
        "kind": kind,
        "source_event_id": event_id,
        "source_stage": stage,
        "operation_points": points,
    }


def clamp(value, min_value, max_value):
    if max_value <= min_value:
        return min_value
    return max(min_value, min(max_value, float(value or 0)))


def unique_frame_id(base, existing):
    frame_id = safe_id(base)
    if frame_id not in existing:
        return frame_id
    index = 1
    while f"{frame_id}_{index}" in existing:
        index += 1
    return f"{frame_id}_{index}"


def safe_id(text):
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(text or "frame")).strip("_") or "frame"


def run_ocr(frame):
    task = first_task_with_ocr()
    if task is None:
        raise RuntimeError("No task with OCR is available.")
    boxes = task.ocr(frame=frame, threshold=0.1, log=False)
    result = []
    for box in boxes or []:
        result.append({
            "text": str(getattr(box, "name", "") or ""),
            "bbox": [
                int(getattr(box, "x", 0)),
                int(getattr(box, "y", 0)),
                int(getattr(box, "width", 0)),
                int(getattr(box, "height", 0)),
            ],
            "confidence": float(getattr(box, "confidence", 0) or 0),
        })
    return result


def first_task_with_ocr():
    executor = getattr(og, "executor", None)
    if executor is None:
        return None
    for task in executor.get_all_tasks():
        if hasattr(task, "ocr"):
            return task
    return None


def enrich_ocr_boxes(boxes, operation_points, width, height):
    enriched = []
    for box in boxes:
        item = dict(box)
        item["near_operation"] = is_near_operation(box.get("bbox") or [], operation_points, width, height)
        enriched.append(item)
    return enriched


def is_near_operation(bbox, operation_points, width, height):
    if len(bbox) < 4 or not operation_points:
        return False
    cx = bbox[0] + bbox[2] / 2
    cy = bbox[1] + bbox[3] / 2
    for point in operation_points:
        px = float(point.get("x") or 0) * width
        py = float(point.get("y") or 0) * height
        if math.hypot(cx - px, cy - py) <= 120:
            return True
    return False


def build_candidate_context(ocr_boxes, spec):
    texts = [box.get("text") for box in ocr_boxes if box.get("text")]
    near_texts = [box.get("text") for box in ocr_boxes if box.get("near_operation") and box.get("text")]
    return {
        "source_stage": spec.get("source_stage"),
        "text_count": len(texts),
        "texts": texts[:30],
        "near_operation_texts": near_texts[:12],
    }


def confirm_frame(package, frame_id, template_name="", notes=""):
    frames = package.load_ocr_frames()
    annotations = package.load_annotations()
    for frame in frames:
        if frame.get("id") == frame_id:
            frame["status"] = FRAME_STATUS_CONFIRMED
            break
    existing = None
    for annotation in annotations:
        if annotation.get("frame_id") == frame_id:
            existing = annotation
            break
    if existing is None:
        annotations.append({
            "frame_id": frame_id,
            "status": ANNOTATION_STATUS_CONFIRMED,
            "template_name": template_name,
            "notes": notes,
            "boxes": [],
        })
    else:
        existing.update({
            "status": ANNOTATION_STATUS_CONFIRMED,
            "template_name": template_name,
            "notes": notes,
        })
    package.save_ocr_frames(frames)
    package.save_annotations(annotations)
