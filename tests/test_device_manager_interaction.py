import importlib


device_manager_module = importlib.import_module("ok.device.DeviceManager")


def make_device_manager(interactions):
    manager = device_manager_module.DeviceManager.__new__(device_manager_module.DeviceManager)
    manager.config = {}
    manager.windows_capture_config = {"interaction": interactions}
    manager.win_interaction_class = device_manager_module.PynputInteraction
    return manager


def test_device_manager_falls_back_from_pynput_without_admin(monkeypatch):
    monkeypatch.setattr(device_manager_module, "is_admin", lambda: False)
    manager = make_device_manager(["Pynput", "ForegroundPostMessage", "PostMessage"])

    manager.fallback_unavailable_windows_interaction()

    assert manager.config["interaction"] == "ForegroundPostMessage"
    assert manager.win_interaction_class is device_manager_module.ForegroundPostMessageInteraction


def test_device_manager_keeps_pynput_when_admin(monkeypatch):
    monkeypatch.setattr(device_manager_module, "is_admin", lambda: True)
    manager = make_device_manager(["Pynput", "ForegroundPostMessage", "PostMessage"])

    manager.fallback_unavailable_windows_interaction()

    assert manager.config == {}
    assert manager.win_interaction_class is device_manager_module.PynputInteraction
