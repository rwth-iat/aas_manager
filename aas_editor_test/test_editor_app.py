import gc
import shutil
import time
from pathlib import Path

# QtWebEngineWidgets must be imported before the QApplication exists (qapp fixture)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import pytest
from PyQt6.QtWidgets import QMessageBox


def waitLoaded(qapp, win) -> None:
    end = time.monotonic() + 30
    while win.mainTreeView.loadingFiles() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)


@pytest.fixture(autouse=True)
def noOldWindows() -> None:
    """Closed windows are garbage in cycles. Collected while Qt lays out their
    trees (a new style sheet does that to all widgets) they crash the process."""
    gc.collect()


@pytest.fixture
def window(qapp: object):
    from aas_editor.editorApp import EditorApp
    from aas_editor.settings.app_settings import AppSettings

    AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue([])  # no files of other tests
    win = EditorApp()
    yield win
    win.close()


@pytest.fixture
def opened(qapp: object, tmp_path: Path, json_file: Path, monkeypatch):
    """Main window with a copy of a JSON file open; closes without asking."""
    from aas_editor.editorApp import EditorApp

    file = tmp_path / "file.json"
    shutil.copy(json_file, file)
    win = EditorApp(str(file))
    waitLoaded(qapp, win)
    yield win
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Discard)
    win.close()
    # Left unapplied, it asks (modal: hangs offscreen) on an undo of a later test
    win.itemPane.jsonView.revert()


def firstItem(win):
    model = win.mainTreeView.model()
    pack = model.index(0, 0)
    return model.index(0, 0, model.index(0, 0, pack))


class TestFreshLayout:
    def test_object_column_wide_enough_for_nested_names(self, window) -> None:
        from aas_editor.settings.app_settings import ATTR_COLUMN_WIDTH

        assert window.mainTreeView.columnWidth(0) >= ATTR_COLUMN_WIDTH

    def test_trees_show_file_order_not_sorted(self, window) -> None:
        for view in (window.mainTreeView, window.itemPane.attrsTreeView):
            assert view.header().sortIndicatorSection() == -1


class TestClose:
    def answering(self, monkeypatch, answers: dict) -> list:
        asked = []

        def question(parent, title, text, buttons=None, default=None):
            asked.append((title, default))
            return answers[title]

        monkeypatch.setattr(QMessageBox, "question", question)
        return asked

    def test_unapplied_json_is_asked_about(self, opened, monkeypatch) -> None:
        pane = opened.itemPane
        opened.mainTreeView.setCurrentIndex(firstItem(opened))
        pane.viewTabs.setCurrentWidget(pane.jsonPage)
        jsonView = pane.jsonView
        assert jsonView.obj is not None
        jsonView.editor.setText(jsonView.editor.text().replace("{", "{ ", 1))
        asked = self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Discard})
        assert opened.close()
        assert [title for title, _ in asked] == ["Unapplied JSON changes"]

    def editJson(self, opened) -> object:
        pane = opened.itemPane
        opened.mainTreeView.setCurrentIndex(firstItem(opened))
        pane.viewTabs.setCurrentWidget(pane.jsonPage)
        jsonView = pane.jsonView
        jsonView.editor.setText(jsonView.editor.text().replace("{", "{ ", 1))
        assert jsonView.isDirty()
        return jsonView

    def test_cancelled_quit_keeps_unapplied_json(self, opened, monkeypatch) -> None:
        jsonView = self.editJson(opened)
        opened.setWindowModified(True)
        next(iter(opened.packTreeModel.openedPacks())).changed = True
        self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Discard,
            "Window Close": QMessageBox.StandardButton.Cancel})
        assert not opened.close()
        assert jsonView.isDirty()

    def test_cancel_at_unapplied_json_keeps_window(self, opened, monkeypatch) -> None:
        jsonView = self.editJson(opened)
        asked = self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Cancel})
        assert not opened.close()
        assert jsonView.isDirty() and len(asked) == 1


    def test_save_is_default_when_quitting_with_changes(self, opened,
                                                        monkeypatch) -> None:
        opened.setWindowModified(True)
        next(iter(opened.packTreeModel.openedPacks())).changed = True
        asked = self.answering(monkeypatch, {
            "Window Close": QMessageBox.StandardButton.Cancel})
        assert not opened.close()
        assert asked == [("Window Close", QMessageBox.StandardButton.Save)]

    def editDetachedJson(self, opened) -> object:
        from aas_editor.widgets import ItemPane

        pane = ItemPane.openItemInNewWindow(firstItem(opened))
        pane.viewTabs.setCurrentWidget(pane.jsonPage)
        pane.jsonView.editor.setText(
            pane.jsonView.editor.text().replace("{", "{ ", 1))
        assert pane.jsonView.isDirty()
        return pane

    def test_detached_window_asks_about_unapplied_json(self, opened,
                                                       monkeypatch) -> None:
        pane = self.editDetachedJson(opened)
        self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Cancel})
        assert not pane.close()
        assert pane.jsonView.isDirty()
        asked = self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Discard})
        assert pane.close()
        assert len(asked) == 1

    def test_quit_asks_once_about_detached_json(self, opened, monkeypatch) -> None:
        self.editDetachedJson(opened)
        asked = self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Discard})
        assert opened.close()
        assert len(asked) == 1

    def test_failed_apply_on_quit_keeps_window(self, opened, monkeypatch) -> None:
        jsonView = self.editJson(opened)
        jsonView.editor.setText(f"{jsonView.editor.text()}}}")
        self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Apply})
        warned = []
        monkeypatch.setattr(QMessageBox, "warning",
                            lambda *a, **k: warned.append(a[1]))
        assert not opened.close()
        assert jsonView.isDirty() and warned == ["JSON changes not applied"]

    def test_cancelled_quit_keeps_detached_windows(self, opened,
                                                   monkeypatch) -> None:
        pane = self.editDetachedJson(opened)
        opened.setWindowModified(True)
        next(iter(opened.packTreeModel.openedPacks())).changed = True
        self.answering(monkeypatch, {
            "Unapplied JSON changes": QMessageBox.StandardButton.Discard,
            "Window Close": QMessageBox.StandardButton.Cancel})
        assert not opened.close()
        assert pane.isVisible()

    def test_detached_windows_close_with_main_window(self, opened) -> None:
        from aas_editor.widgets import ItemPane

        pane = ItemPane.openItemInNewWindow(firstItem(opened))
        assert opened.close()
        assert not pane.isVisible()


def test_removed_object_drops_unapplied_json(opened, monkeypatch) -> None:
    from aas_editor.settings.app_settings import CLEAR_ROW_ROLE, NOT_GIVEN

    jsonView = TestClose().editJson(opened)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[1])
                        or QMessageBox.StandardButton.Apply)
    tree = opened.mainTreeView
    source = tree.model().mapToSource(firstItem(opened))
    assert source.model().setData(source, NOT_GIVEN, CLEAR_ROW_ROLE)
    assert asked == []  # nothing left to apply it to
    assert not jsonView.isDirty()


class TestItemPaneFollowsReplace:
    def test_detail_tab_shows_replacing_object(self, opened) -> None:
        import copy

        from PyQt6.QtCore import Qt

        from aas_editor.settings.app_settings import OBJECT_ROLE

        tree = opened.mainTreeView
        index = firstItem(opened)
        tree.setCurrentIndex(index)
        new = copy.deepcopy(index.data(OBJECT_ROLE))
        new.parent = None
        tree._setItemData(index, new, Qt.ItemDataRole.EditRole)
        assert opened.itemPane.attrsTreeView.sourceModel().mainObj is new


    def test_replaced_parent_keeps_selection_and_typed_json(self, opened,
                                                            monkeypatch) -> None:
        """Undo of an edit of the parent, with its child shown."""
        import copy

        from PyQt6.QtCore import Qt

        from aas_editor.settings.app_settings import NAME_ROLE, OBJECT_ROLE

        asked = []
        monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[1])
                            or QMessageBox.StandardButton.Discard)
        tree, pane = opened.mainTreeView, opened.itemPane
        model = tree.model()
        pack = model.index(0, 0)
        parent = next(model.index(0, 0, group) for row in range(model.rowCount(pack))
                      if (group := model.index(row, 0, pack)).data(NAME_ROLE)
                      == "submodels")
        new = copy.deepcopy(parent.data(OBJECT_ROLE))
        assert tree._setItemData(parent, new, Qt.ItemDataRole.EditRole)
        child = model.index(0, 0, parent)
        name = child.data(NAME_ROLE)
        assert name
        tree.setCurrentIndex(child)
        pane.viewTabs.setCurrentWidget(pane.jsonPage)
        pane.jsonView.editor.append(" ")
        tree.onUndo()
        assert tree.currentIndex().data(NAME_ROLE) == name
        assert pane.packItem.data(OBJECT_ROLE) is tree.currentIndex().data(OBJECT_ROLE)
        assert pane.jsonView.isDirty() and asked == []


def test_orientation_is_restored(qapp) -> None:
    from PyQt6.QtCore import Qt

    from aas_editor.editorApp import EditorApp

    first = EditorApp()
    try:
        for orientation in (Qt.Orientation.Vertical, Qt.Orientation.Horizontal):
            first.setOrientation(orientation)
            first.writeSettings()
            second = EditorApp()
            assert second.splitter.orientation() == orientation
            second.close()
    finally:
        first.close()


def test_file_list_is_saved_as_text(opened) -> None:
    from aas_editor.settings.app_settings import SETTINGS, AppSettings

    opened.writeSettings()
    SETTINGS.sync()
    stored = Path(SETTINGS.fileName()).read_text()
    assert "PyQt_PyObject" not in stored
    assert [Path(f).name for f in AppSettings.AAS_FILES_TO_OPEN_ON_START.value()] \
        == ["file.json"]


def test_title_names_current_file(opened) -> None:
    opened.mainTreeView.setCurrentIndex(firstItem(opened))
    assert opened.windowTitle().startswith("file.json")


def test_file_actions_after_closing_the_last_file(opened) -> None:
    view = opened.mainTreeView
    view.setCurrentIndex(view.model().index(0, 0))
    assert view.saveAct.text() == "Save file.json"

    view.closeAct.trigger()

    assert view.saveAct.text() == view.saveAct.toolTip() == "Save"
    assert not any(act.isEnabled()
                   for act in (view.saveAct, view.saveAllAct, view.closeAllAct))


def test_menus_show_current_theme_and_orientation(window) -> None:
    from PyQt6.QtCore import Qt

    window.setOrientation(Qt.Orientation.Horizontal)
    assert (
        window.setHOrientationAct.isChecked()
        and not window.setVOrientationAct.isChecked()
    )
    window.toggleTheme("light")
    assert [a.text() for a in window.themeActs if a.isChecked()] == ["light"]
    window.toggleTheme("grey")
    window.setOrientation(Qt.Orientation.Vertical)


def test_menu_bar_columns_is_the_header_menu(window) -> None:
    # A copy taken at startup missed later rebuilds of the menu
    header = window.mainTreeView.header()
    assert header.menu in [act.menu() for act in window.menubar.actions()]


def test_columns_menu_actions_show_their_columns(window) -> None:
    header = window.mainTreeView.header()

    def shown() -> list:
        return [header.text(i) for i in range(header.count())
                if not header.isSectionHidden(i)]

    actions = {act.text(): act for act in header.menu.actions()}
    actions["Hide all columns"].trigger()
    assert len(shown()) == 1
    actions["Show all columns"].trigger()
    assert len(shown()) == header.count()
    byType = actions["Show Columns for Attributes of Type"].menu().actions()[0]
    byType.trigger()
    assert 1 < len(shown()) < header.count()


def test_opening_items_does_not_pile_up_header_menus(opened, qapp) -> None:
    from PyQt6.QtCore import QCoreApplication, QEvent
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import QMenu

    pane = opened.itemPane

    def headerChildren() -> tuple:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        header = pane.attrsTreeView.header()
        return len(header.findChildren(QMenu)), len(header.findChildren(QAction))

    pack = opened.mainTreeView.model().index(0, 0)
    pane.openItem(firstItem(opened))
    pane.openItem(pack)
    before = headerChildren()
    for _ in range(20):
        pane.openItem(firstItem(opened))
        pane.openItem(pack)
    assert headerChildren() == before


def test_toolbar_new_file_uses_default_type(window, monkeypatch) -> None:
    from PyQt6.QtWidgets import QFileDialog
    from aas_editor.settings.app_settings import AppSettings

    asked = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *args, **kwargs: (asked.append(args[2]), ("", ""))[1])
    monkeypatch.setattr(AppSettings.DEFAULT_NEW_FILETYPE, "value", lambda: "xml")
    [newFile] = [action for label, action in window.toolBar._buttons
                 if label == "New File"]
    newFile.trigger()
    assert asked and asked[0].endswith(".xml")


def test_check_without_files_says_so(window, qapp) -> None:
    window.problemsPanel.check()
    end = time.monotonic() + 10
    while (
        window.problemsPanel.summaryLabel.text() == "Checking…"
        and time.monotonic() < end
    ):
        qapp.processEvents()
    assert window.problemsPanel.summaryLabel.text() == "No files open"


def test_removed_theme_falls_back_to_default(qapp) -> None:
    from aas_editor.editorApp import EditorApp
    from aas_editor.settings.app_settings import DEFAULT_THEME, AppSettings

    AppSettings.THEME.setValue("default")
    win = EditorApp()
    try:
        assert win.currTheme == DEFAULT_THEME
        assert "default" not in win.themes
    finally:
        win.close()


class TestToleranceNotice:
    @pytest.fixture
    def tolerant(self, window, tmp_path, json_file):
        from aas_editor.package import Package

        broken = tmp_path / "broken.json"
        broken.write_text(json_file.read_text().replace(
            '"valueType": "xs:string"', '"valueType": "xs:strin"', 1))
        pack = Package(broken, failsafe=True)
        assert pack.dropped
        window.mainTreeView.add_pack_to_tree(pack)
        window.showDroppedObjects(pack)
        assert window._notices
        window.mainTreeView.setCurrentIndex(window.mainTreeView.model().index(0, 0))
        return window, pack

    def test_saving_over_the_file_removes_it(self, tolerant, monkeypatch) -> None:
        window, pack = tolerant
        monkeypatch.setattr(type(window.mainTreeView), "_askSaveWithoutDropped",
                            lambda self, p: QMessageBox.StandardButton.Save)
        assert window.mainTreeView.savePack(pack)
        assert not window._notices

    def test_closing_the_file_removes_it(self, tolerant) -> None:
        window, pack = tolerant
        window.mainTreeView.closeFile(window.mainTreeView.model().index(0, 0))
        assert not window._notices
