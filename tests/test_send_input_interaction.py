from types import SimpleNamespace

from ok.device.interaction_methods import send_input


class FakeHwndWindow:
    top_hwnd = 100
    hwnd = 100

    def __init__(self):
        self.updated = 0
        self.brought_to_front = False

    def do_update_window_size(self):
        self.updated += 1

    def is_foreground(self):
        return True

    def bring_to_front(self):
        self.brought_to_front = True


class FakeUser32:
    def __init__(self):
        self.attach_calls = []

    def AttachThreadInput(self, current_thread, target_thread, attach):
        self.attach_calls.append((current_thread, target_thread, attach))
        return True


class FakeKernel32:
    def GetCurrentThreadId(self):
        return 30


def test_send_input_foreground_uses_kernel32_for_current_thread(monkeypatch):
    monkeypatch.setattr(send_input.win32gui, "IsWindow", lambda hwnd: True)
    monkeypatch.setattr(send_input.win32gui, "IsIconic", lambda hwnd: False)
    monkeypatch.setattr(send_input.win32gui, "ShowWindow", lambda hwnd, flag: None)
    monkeypatch.setattr(send_input.win32gui, "BringWindowToTop", lambda hwnd: None)
    monkeypatch.setattr(send_input.win32gui, "SetWindowPos", lambda *args: None)
    monkeypatch.setattr(send_input.win32gui, "GetForegroundWindow", lambda: 200)
    monkeypatch.setattr(send_input.win32gui, "SetForegroundWindow", lambda hwnd: None)
    monkeypatch.setattr(
        send_input.win32process,
        "GetWindowThreadProcessId",
        lambda hwnd: (10 if hwnd == 200 else 20, 1),
    )
    monkeypatch.setattr(send_input.time, "sleep", lambda seconds: None)

    interaction = send_input.SendInputInteraction.__new__(send_input.SendInputInteraction)
    interaction.capture = SimpleNamespace(width=100, height=100)
    interaction.hwnd_window = FakeHwndWindow()
    interaction.user32 = FakeUser32()
    interaction.kernel32 = FakeKernel32()
    interaction.check_clickable = True

    assert interaction._force_foreground() is True
    assert interaction.user32.attach_calls == [
        (30, 10, True),
        (30, 20, True),
        (30, 20, False),
        (30, 10, False),
    ]
