from PySide6.QtWidgets import QHBoxLayout
from qfluentwidgets import IndicatorPosition, PushButton, SwitchButton

from ok import og
from ok.gui.tasks.ConfigLabelAndWidget import ConfigLabelAndWidget


class LabelAndSwitchButtons(ConfigLabelAndWidget):
    def __init__(self, config_desc, config, key: str, buttons_config):
        super().__init__(config_desc, config, key)

        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(0, 0, 0, 0)
        button_layout.setSpacing(8)

        self.switch_button = SwitchButton(indicatorPos=IndicatorPosition.RIGHT)
        self.switch_button.setOnText(self.tr("Yes"))
        self.switch_button.setOffText(self.tr("No"))
        self.switch_button.checkedChanged.connect(self.check_changed)
        button_layout.addWidget(self.switch_button)

        if isinstance(buttons_config, dict):
            buttons_config = [buttons_config]

        for btn_info in buttons_config:
            text = btn_info.get("text", key)
            icon = btn_info.get("icon")
            callback = btn_info.get("callback")

            translated_text = og.app.tr(text)
            if icon:
                btn = PushButton(icon, translated_text)
            else:
                btn = PushButton(translated_text)
            if callback:
                btn.clicked.connect(callback)
            button_layout.addWidget(btn)

        self.add_layout(button_layout, stretch=0)
        self.update_value()

    def update_value(self):
        value = bool(self.config.get(self.key))
        if self.switch_button.isChecked() != value:
            self.switch_button.setChecked(value)

    def check_changed(self, checked):
        self.update_config(checked)
