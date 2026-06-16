from PySide6.QtWidgets import QHBoxLayout, QSizePolicy
from qfluentwidgets import PushButton


TOOLBAR_BUTTON_HEIGHT = 32
TOOLBAR_BUTTON_SPACING = 6


def create_action_button(icon, text, enabled=True):
    button = PushButton(icon, text)
    button.setEnabled(enabled)
    button.setMinimumHeight(TOOLBAR_BUTTON_HEIGHT)
    button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return button


def create_action_toolbar(buttons):
    toolbar = QHBoxLayout()
    toolbar.setContentsMargins(0, 0, 0, 0)
    toolbar.setSpacing(TOOLBAR_BUTTON_SPACING)
    for button in buttons:
        toolbar.addWidget(button)
    toolbar.addStretch(1)
    return toolbar
