# QtWebEngineWidgets must be imported before the QApplication exists (qapp fixture)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import pytest


@pytest.fixture
def window(qapp: object):
    from aas_editor.editorApp import EditorApp

    win = EditorApp()
    yield win
    win.close()


class TestFreshLayout:
    def test_object_column_wide_enough_for_nested_names(self, window) -> None:
        from aas_editor.settings.app_settings import ATTR_COLUMN_WIDTH

        assert window.mainTreeView.columnWidth(0) >= ATTR_COLUMN_WIDTH

    def test_trees_show_file_order_not_sorted(self, window) -> None:
        for view in (window.mainTreeView, window.itemPane.attrsTreeView):
            assert view.header().sortIndicatorSection() == -1
