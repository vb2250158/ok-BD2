import copy

from ok import OK

from run_bd2_behavior_tree import config


def patch_qfluentwidgets_setting_icon():
    try:
        from qfluentwidgets.components.settings import setting_card
        from qfluentwidgets.components.widgets.icon_widget import IconWidget

        def compatible_init(self, icon=None, parent=None):
            IconWidget.__init__(self, parent)
            self._icon = icon

        setting_card.SettingIconWidget.__init__ = compatible_init
    except Exception:
        pass


def main():
    patch_qfluentwidgets_setting_icon()
    gui_config = copy.deepcopy(config)
    gui_config["use_gui"] = True
    gui_config["check_mutex"] = False
    gui_config["onetime_tasks"] = []
    gui_config["trigger_tasks"] = []
    OK(gui_config).start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
