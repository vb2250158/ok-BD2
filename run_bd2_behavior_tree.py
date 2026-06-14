import copy

from ok import OK


config = {
    "gui_title": "BD2 OK Behavior Tree",
    "version": "dev-bd2",
    "debug": True,
    "use_gui": False,
    "check_mutex": False,
    "analytics": None,
    "config_folder": "configs_bd2_headless",
    "screenshots_folder": "screenshots",
    "click_screenshots_folder": "click_screenshots",
    "template_matching": {
        "coco_feature_json": "ok_templates/coco_annotations.json",
        "default_horizontal_variance": 0.08,
        "default_vertical_variance": 0.08,
        "default_threshold": 0.72
    },
    "behavior_tree": {
        "tree_folder": "ok_tasks/trees"
    },
    "windows": {
        "title": None,
        "exe": ["BrownDust II.exe"],
        "hwnd_class": "UnityWndClass",
        "start_exe": False,
        "interaction": ["SendInput", "Pynput", "PostMessage", "ForegroundPostMessage", "PyDirect"],
        "capture_method": ["WGC", "BitBlt", "DXGI"]
    },
    "onetime_tasks": [],
    "trigger_tasks": []
}


def main():
    ok = OK(copy.deepcopy(config))
    return 0 if ok.run_task("BD2每日领奖行为树", exit_after=True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
