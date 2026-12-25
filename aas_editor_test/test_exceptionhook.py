import sys

import pytest


class FakeMessageBox:
    Icon = type("Icon", (), {"Critical": None})
    ButtonRole = type("ButtonRole", (), {"AcceptRole": 0, "DestructiveRole": 1})
    instances: list["FakeMessageBox"] = []
    click = "Continue"

    def __init__(self, parent: object) -> None:
        self.detailedText = ""
        self.buttons = {}
        FakeMessageBox.instances.append(self)

    def setIcon(self, icon: object) -> None:
        pass

    def setTextFormat(self, textFormat: object) -> None:
        pass

    def setText(self, text: str) -> None:
        pass

    def setInformativeText(self, text: str) -> None:
        self.informativeText = text

    def setDetailedText(self, text: str) -> None:
        self.detailedText = text

    def addButton(self, text: str, role: int) -> str:
        self.buttons[text] = role
        return text

    def setDefaultButton(self, button: str) -> None:
        pass

    def clickedButton(self) -> str:
        return FakeMessageBox.click

    def exec(self) -> int:
        return 0


def raiseBoom() -> None:
    raise ValueError("boom")


@pytest.fixture
def hook(monkeypatch: pytest.MonkeyPatch):
    # importing the module installs its excepthook; restore it after the test
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    from aas_editor.utils import exceptionhook

    # an EditorApp from an earlier test may have registered its recovery save
    monkeypatch.setattr(exceptionhook, "_on_crash_callback", None)
    monkeypatch.setattr(exceptionhook.QtWidgets, "QMessageBox", FakeMessageBox)
    FakeMessageBox.instances.clear()
    try:
        raiseBoom()
    except ValueError:
        excInfo = sys.exc_info()
    return lambda: exceptionhook.handle_exception(*excInfo), exceptionhook


def test_crash_dialog_shows_formatted_traceback(hook, monkeypatch) -> None:
    handle, exceptionhook = hook
    monkeypatch.setattr(FakeMessageBox, "click", "Quit")
    with pytest.raises(SystemExit):
        handle()

    detailedText = FakeMessageBox.instances[-1].detailedText
    assert "<traceback object" not in detailedText
    assert "raiseBoom" in detailedText
    assert "ValueError: boom" in detailedText
    assert exceptionhook._handling_exception is False


def test_user_can_continue_working(hook) -> None:
    handle, exceptionhook = hook
    handle()  # no SystemExit
    assert set(FakeMessageBox.instances[-1].buttons) == {"Continue", "Quit"}
    assert exceptionhook._handling_exception is False


@pytest.mark.parametrize("backedUp", [True, False])
def test_box_says_whether_changes_were_backed_up(hook, backedUp) -> None:
    handle, exceptionhook = hook
    exceptionhook.set_crash_callback(lambda: backedUp)
    handle()
    text = FakeMessageBox.instances[-1].informativeText
    assert ("Unsaved changes were backed up." in text) is backedUp
    assert ("could not be backed up" in text) is not backedUp
