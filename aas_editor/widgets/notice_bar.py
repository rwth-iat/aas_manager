#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""A notice with actions that does not block the window, e.g. a file that
could not be opened."""
from typing import Dict, List

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, \
    QVBoxLayout, QWidget

from aas_editor.settings.icons import CLOSE_ICON


class NoticeBar(QFrame):
    actionClicked = pyqtSignal(str)  # the action's text
    closed = pyqtSignal()

    def __init__(self, text: str, actions: List[str],
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self.setObjectName("noticeBar")
        self.setStyleSheet(
            "#noticeBar { background: rgba(230, 160, 0, 0.18); border-radius: 3px; "
            "border: 1px solid rgba(230, 160, 0, 0.6); }"
            "#noticeBar QLabel { background: transparent; border: none; }")
        self.label = QLabel(f"⚠ {text}", self, wordWrap=True,
                            textFormat=Qt.TextFormat.PlainText)
        self.closeBtn = QToolButton(self, icon=CLOSE_ICON, autoRaise=True,
                                    toolTip="Dismiss")
        self.closeBtn.clicked.connect(self._close)
        self.buttons: Dict[str, QPushButton] = {}
        buttons = QHBoxLayout()
        for action in actions:
            button = QPushButton(action, self)
            button.clicked.connect(lambda _, a=action: self.actionClicked.emit(a))
            self.buttons[action] = button
            buttons.addWidget(button)
        buttons.addStretch()
        top = QHBoxLayout()
        top.addWidget(self.label, 1)
        top.addWidget(self.closeBtn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 4, 4)
        layout.addLayout(top)
        layout.addLayout(buttons)

    def _close(self) -> None:
        self.closed.emit()
        self.hide()
        self.deleteLater()
