import math
import os
import threading
import time

import cv2
import win32gui
from pynput import mouse

from ok import og
from ok.gui.Communicate import communicate
from ok.gui.video_template.store import VideoTemplateStore
from ok.util.logger import Logger


logger = Logger.get_logger(__name__)


class VideoTemplateRecorder:
    """Records clean capture frames plus click/drag facts into a package."""

    def __init__(self, store=None, fps=10):
        self.store = store or VideoTemplateStore()
        self.fps = fps
        self.package = None
        self.is_recording = False
        self.events = []
        self.frame_count = 0
        self.started_at = 0
        self.mouse_listener = None
        self.record_thread = None
        self.writer = None
        self.target_hwnd = None
        self.current_down = None
        self._lock = threading.Lock()

    def start(self, preview_settings=None):
        if self.is_recording:
            return self.package
        capture_method = getattr(og.device_manager, "capture_method", None)
        if capture_method is None:
            raise RuntimeError("No capture method available. Please start capture first.")
        frame = capture_method.get_frame()
        if frame is None:
            raise RuntimeError("Failed to capture the first frame.")

        height, width = frame.shape[:2]
        self.package = self.store.create_package({
            "width": width,
            "height": height,
            "fps": self.fps,
            "preview_settings": preview_settings or {},
            "capture_method": str(getattr(getattr(og.device_manager, "config", {}), "get", lambda *_: "")("capture", "")),
        })
        self.events = []
        self.frame_count = 0
        self.started_at = time.time()
        self.is_recording = True
        self.target_hwnd = getattr(getattr(og.device_manager, "hwnd_window", None), "hwnd", None)
        self.current_down = None

        self.mouse_listener = mouse.Listener(on_click=self._on_click, on_move=self._on_move)
        self.mouse_listener.start()
        communicate.window.connect(self._on_window)
        self.record_thread = threading.Thread(target=self._record_loop, name="VideoTemplateRecorder", daemon=True)
        self.record_thread.start()
        return self.package

    def stop(self):
        if not self.is_recording:
            return self.package
        self.is_recording = False
        if self.mouse_listener:
            self.mouse_listener.stop()
            self.mouse_listener = None
        try:
            communicate.window.disconnect(self._on_window)
        except Exception:
            pass
        if self.record_thread:
            self.record_thread.join(timeout=3)
            self.record_thread = None
        if self.writer is not None:
            self.writer.release()
            self.writer = None
        if self.current_down:
            self.current_down = None

        duration = max(0, time.time() - self.started_at)
        with self._lock:
            events = list(self.events)
        self.package.save_events(events)
        self.package.update_meta(duration_seconds=duration, frame_count=self.frame_count,
                                 event_count=len(events), stopped_at=time.time())
        return self.package

    def elapsed_seconds(self):
        if not self.started_at:
            return 0
        return max(0, time.time() - self.started_at)

    def event_count(self):
        with self._lock:
            return len(self.events)

    def _record_loop(self):
        capture_method = getattr(og.device_manager, "capture_method", None)
        frame_interval = 1 / max(1, self.fps)
        while self.is_recording:
            start = time.time()
            try:
                frame = capture_method.get_frame() if capture_method else None
                if frame is not None:
                    self._write_frame(frame)
            except Exception as e:
                logger.error(f"video template record frame failed: {e}")
            sleep_time = frame_interval - (time.time() - start)
            if sleep_time > 0:
                time.sleep(sleep_time)

    def _write_frame(self, frame):
        if self.writer is None:
            height, width = frame.shape[:2]
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            self.writer = cv2.VideoWriter(self.package.recording_path, fourcc, self.fps, (width, height))
            if not self.writer.isOpened():
                raise RuntimeError(f"Failed to open video writer: {self.package.recording_path}")
        self.writer.write(frame)
        self.frame_count += 1

    def _on_window(self, visible, *args):
        if not visible:
            self.current_down = None

    def _on_click(self, x, y, button, pressed):
        if not self.is_recording:
            return
        rel_x, rel_y = self._relative_coords(x, y)
        if not self._inside_capture(rel_x, rel_y):
            return
        now = time.time()
        event_time = now - self.started_at
        button_text = self._button_text(button)
        if pressed:
            self.current_down = {
                "time": event_time,
                "screen_x": x,
                "screen_y": y,
                "x": rel_x,
                "y": rel_y,
                "button": button_text,
                "path": [{"time": event_time, "x": rel_x, "y": rel_y}],
            }
            return

        down = self.current_down
        self.current_down = None
        if not down or down.get("button") != button_text:
            return
        distance = math.hypot(rel_x - down["x"], rel_y - down["y"])
        duration = max(0, event_time - down["time"])
        with self._lock:
            event_id = f"event_{len(self.events) + 1:04d}"
            if distance < 0.02 and duration < 0.6:
                self.events.append({
                    "id": event_id,
                    "type": "click",
                    "time": down["time"],
                    "x": down["x"],
                    "y": down["y"],
                    "button": button_text,
                    "down_time": duration,
                })
            else:
                path = list(down.get("path") or [])
                if not path or path[-1].get("time") != event_time:
                    path.append({"time": event_time, "x": rel_x, "y": rel_y})
                self.events.append({
                    "id": event_id,
                    "type": "drag",
                    "time": down["time"],
                    "end_time": event_time,
                    "from_x": down["x"],
                    "from_y": down["y"],
                    "to_x": rel_x,
                    "to_y": rel_y,
                    "button": button_text,
                    "duration": duration,
                    "path": path,
                })

    def _on_move(self, x, y):
        if not self.is_recording or not self.current_down:
            return
        rel_x, rel_y = self._relative_coords(x, y)
        if not self._inside_capture(rel_x, rel_y):
            return
        event_time = time.time() - self.started_at
        path = self.current_down.setdefault("path", [])
        if path and math.hypot(rel_x - path[-1]["x"], rel_y - path[-1]["y"]) < 0.01:
            return
        path.append({"time": event_time, "x": rel_x, "y": rel_y})

    def _relative_coords(self, x, y):
        try:
            hwnd_window = getattr(og.device_manager, "hwnd_window", None)
            if hwnd_window is not None and hwnd_window.hwnd == self.target_hwnd:
                rel_x = x - (hwnd_window.x + hwnd_window.real_x_offset)
                rel_y = y - (hwnd_window.y + hwnd_window.real_y_offset)
                width = hwnd_window.real_width or hwnd_window.width
                height = hwnd_window.real_height or hwnd_window.height
                return self._normalize(rel_x, rel_y, width, height)
            if self.target_hwnd:
                client_pos = win32gui.ClientToScreen(self.target_hwnd, (0, 0))
                left, top, right, bottom = win32gui.GetClientRect(self.target_hwnd)
                return self._normalize(x - client_pos[0], y - client_pos[1], right - left, bottom - top)
        except Exception:
            pass
        return self._normalize(x, y, getattr(og.device_manager, "width", 0), getattr(og.device_manager, "height", 0))

    @staticmethod
    def _normalize(x, y, width, height):
        if width > 0 and height > 0:
            return x / width, y / height
        return x, y

    @staticmethod
    def _inside_capture(x, y):
        return 0 <= x <= 1 and 0 <= y <= 1

    @staticmethod
    def _button_text(button):
        if button == mouse.Button.right:
            return "right"
        if button == mouse.Button.middle:
            return "middle"
        return "left"
