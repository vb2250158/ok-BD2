import ctypes
import time

import win32con
import win32gui
import win32process

from ok.device.capture_methods.base import BaseCaptureMethod
from ok.device.interaction_methods.base import BaseInteraction
from ok.util.logger import Logger


logger = Logger.get_logger(__name__)


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _Input(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("mi", _MouseInput)]


class SendInputInteraction(BaseInteraction):
    name = "SendInput"

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_ABSOLUTE = 0x8000
    MOUSEEVENTF_VIRTUALDESK = 0x4000

    def __init__(self, capture: BaseCaptureMethod, hwnd_window):
        super().__init__(capture)
        self.hwnd_window = hwnd_window
        self.user32 = ctypes.windll.user32
        self.kernel32 = ctypes.windll.kernel32
        self.check_clickable = True

    def clickable(self):
        if not self.check_clickable:
            return True
        return self.hwnd_window.is_foreground()

    def should_capture(self):
        if self.clickable():
            return True
        return self._force_foreground()

    def on_run(self):
        self._force_foreground()
        time.sleep(0.15)

    def _abs_coords(self, x, y):
        if x == -1 or y == -1:
            x = int(self.capture.width * 0.5)
            y = int(self.capture.height * 0.5)
        return self.capture.get_abs_cords(int(x), int(y))

    def _virtual_desktop_coords(self, x, y):
        vx = self.user32.GetSystemMetrics(76)
        vy = self.user32.GetSystemMetrics(77)
        vw = self.user32.GetSystemMetrics(78)
        vh = self.user32.GetSystemMetrics(79)
        abs_x = int((x - vx) * 65535 / max(1, vw - 1))
        abs_y = int((y - vy) * 65535 / max(1, vh - 1))
        return abs_x, abs_y

    def _send_mouse(self, flags, x, y):
        abs_x, abs_y = self._virtual_desktop_coords(x, y)
        event_flags = flags | self.MOUSEEVENTF_ABSOLUTE | self.MOUSEEVENTF_VIRTUALDESK
        event = _Input(0, _MouseInput(abs_x, abs_y, 0, event_flags, 0, None))
        sent = self.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))
        if sent != 1:
            logger.warning(f"SendInput mouse event failed flags={flags} x={x} y={y}")
        return sent == 1

    def _button_flags(self, key):
        if key == "right":
            return self.MOUSEEVENTF_RIGHTDOWN, self.MOUSEEVENTF_RIGHTUP
        if key == "middle":
            return self.MOUSEEVENTF_MIDDLEDOWN, self.MOUSEEVENTF_MIDDLEUP
        return self.MOUSEEVENTF_LEFTDOWN, self.MOUSEEVENTF_LEFTUP

    def _force_foreground(self):
        self.hwnd_window.do_update_window_size()
        hwnds = [
            hwnd for hwnd in (
                getattr(self.hwnd_window, "top_hwnd", 0),
                getattr(self.hwnd_window, "hwnd", 0),
            )
            if hwnd
        ]
        for hwnd in dict.fromkeys(hwnds):
            try:
                if not win32gui.IsWindow(hwnd):
                    continue
                if win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                else:
                    win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetWindowPos(
                    hwnd,
                    win32con.HWND_TOP,
                    0,
                    0,
                    0,
                    0,
                    win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_SHOWWINDOW,
                )

                foreground = win32gui.GetForegroundWindow()
                current_thread = self.kernel32.GetCurrentThreadId()
                foreground_thread = win32process.GetWindowThreadProcessId(foreground)[0] if foreground else 0
                target_thread = win32process.GetWindowThreadProcessId(hwnd)[0]
                attached_foreground = False
                attached_target = False
                try:
                    if foreground_thread and foreground_thread != current_thread:
                        attached_foreground = bool(self.user32.AttachThreadInput(current_thread, foreground_thread, True))
                    if target_thread and target_thread != current_thread:
                        attached_target = bool(self.user32.AttachThreadInput(current_thread, target_thread, True))
                    win32gui.SetForegroundWindow(hwnd)
                finally:
                    if attached_target:
                        self.user32.AttachThreadInput(current_thread, target_thread, False)
                    if attached_foreground:
                        self.user32.AttachThreadInput(current_thread, foreground_thread, False)

                time.sleep(0.1)
                self.hwnd_window.do_update_window_size()
                if self.clickable():
                    logger.info(f"SendInputInteraction foreground hwnd={hwnd}")
                    return True
            except Exception as exc:
                logger.warning(f"SendInputInteraction foreground failed hwnd={hwnd}: {exc}")

        self.hwnd_window.bring_to_front()
        time.sleep(0.15)
        return self.clickable()

    def _ensure_foreground(self):
        if self.clickable():
            return True
        if self._force_foreground():
            return True
        logger.warning("SendInputInteraction skipped input because target window is not foreground")
        return False

    def move(self, x, y):
        if not self._ensure_foreground():
            return
        abs_x, abs_y = self._abs_coords(x, y)
        self._send_mouse(self.MOUSEEVENTF_MOVE, abs_x, abs_y)

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.01, move=True, key="left"):
        super().click(x, y, name=name)
        if not self._ensure_foreground():
            return
        abs_x, abs_y = self._abs_coords(x, y)
        down, up = self._button_flags(key)
        if move:
            self._send_mouse(self.MOUSEEVENTF_MOVE, abs_x, abs_y)
            time.sleep(0.02)
        self._send_mouse(down, abs_x, abs_y)
        time.sleep(down_time)
        self._send_mouse(up, abs_x, abs_y)

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        if not self._ensure_foreground():
            return
        abs_x, abs_y = self._abs_coords(x, y)
        down, _ = self._button_flags(key)
        self._send_mouse(self.MOUSEEVENTF_MOVE, abs_x, abs_y)
        time.sleep(0.02)
        self._send_mouse(down, abs_x, abs_y)

    def mouse_up(self, key="left"):
        if not self._ensure_foreground():
            return
        x, y = win32gui.GetCursorPos()
        _, up = self._button_flags(key)
        self._send_mouse(up, x, y)

    def swipe(self, x1, y1, x2, y2, duration, settle_time=0):
        if not self._ensure_foreground():
            return
        start_x, start_y = self._abs_coords(x1, y1)
        end_x, end_y = self._abs_coords(x2, y2)
        self._send_mouse(self.MOUSEEVENTF_MOVE, start_x, start_y)
        time.sleep(0.1)
        self._send_mouse(self.MOUSEEVENTF_LEFTDOWN, start_x, start_y)
        time.sleep(0.04)

        steps = self.swipe_steps(duration, minimum=18)
        for index in range(1, steps + 1):
            x = start_x + int((end_x - start_x) * index / steps)
            y = start_y + int((end_y - start_y) * index / steps)
            self._send_mouse(self.MOUSEEVENTF_MOVE, x, y)
            time.sleep(0.012)

        if settle_time > 0:
            time.sleep(settle_time)
        self._send_mouse(self.MOUSEEVENTF_LEFTUP, end_x, end_y)

    def send_key(self, key, down_time=0.01):
        logger.warning("SendInputInteraction.send_key is not implemented yet")

    def input_text(self, text):
        logger.warning("SendInputInteraction.input_text is not implemented yet")
