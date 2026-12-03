# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from pathlib import Path

import pytest

from aas_editor_test.test_deep_search import pack  # noqa: F401  fixture

PLUGIN = '''
from aas_editor.views import ItemView, registerView


@registerView
class {name}(ItemView):
    name = "{name}"

    @staticmethod
    def match(obj) -> int:
        return 0
'''


@pytest.fixture
def views(qapp):
    from aas_editor import views

    saved = list(views.SPECIFIC_VIEWS)
    yield views
    views.SPECIFIC_VIEWS[:] = saved


def write(folder: Path, name: str, text: str) -> Path:
    file = folder / name
    file.write_text(text)
    return file


def names(views) -> list:
    return [view.name for view in views.SPECIFIC_VIEWS]


def test_plugins_register_views(views, tmp_path) -> None:
    from aas_editor.views.plugins import loadPlugins

    write(tmp_path, "b_view.py", PLUGIN.format(name="BView"))
    write(tmp_path, "a_view.py", PLUGIN.format(name="AView"))
    errors = loadPlugins(tmp_path)
    assert errors == []
    assert names(views)[-2:] == ["AView", "BView"]  # file name order


def test_broken_plugin_is_reported_others_still_load(views, tmp_path) -> None:
    from aas_editor.views.plugins import loadPlugins

    write(tmp_path, "a_broken.py", "raise RuntimeError('boom')\n")
    write(tmp_path, "b_syntax.py", "def (:\n")
    write(tmp_path, "c_good.py", PLUGIN.format(name="Good"))
    errors = loadPlugins(tmp_path)
    assert [file.name for file, _ in errors] == ["a_broken.py", "b_syntax.py"]
    assert "boom" in errors[0][1]
    assert names(views)[-1] == "Good"


def test_private_and_other_files_are_skipped(views, tmp_path) -> None:
    from aas_editor.views.plugins import loadPlugins

    write(tmp_path, "_helper.py", "raise RuntimeError('must not load')\n")
    write(tmp_path, "notes.txt", "not python")
    before = len(views.SPECIFIC_VIEWS)
    assert loadPlugins(tmp_path) == []
    assert len(views.SPECIFIC_VIEWS) == before


def test_missing_folder_is_no_error(views, tmp_path) -> None:
    from aas_editor.views.plugins import loadPlugins

    assert loadPlugins(tmp_path / "missing") == []


def test_plugin_folder_is_next_to_settings(qapp) -> None:
    from aas_editor.settings.app_settings import LOG_FILE, PLUGINS_DIR

    assert PLUGINS_DIR.parent == LOG_FILE.parent
    assert PLUGINS_DIR.name == "plugins"


def test_readme_example_plugin_works(views, tmp_path) -> None:
    import re

    from basyx.aas import model
    from PyQt6.QtGui import QStandardItem, QStandardItemModel

    from aas_editor.settings.app_settings import OBJECT_ROLE
    from aas_editor.views.plugins import loadPlugins

    readme = (Path(__file__).parent.parent / "README.md").read_text()
    plugins = readme[readme.index("## Plugins"):readme.index("## License")]
    [code] = re.findall(r"```python\n(.*?)```", plugins, flags=re.S)
    write(tmp_path, "big_value.py", code)
    assert loadPlugins(tmp_path) == []
    prop = model.Property("P", model.datatypes.String, value="42")
    [viewCls] = views.specificViews(prop)
    item = QStandardItem()
    item.setData(prop, OBJECT_ROLE)
    itemModel = QStandardItemModel()
    itemModel.appendRow(item)
    view = viewCls(None)
    view.showItem(item.index())
    assert view.widget.text() == "42"


def test_plugin_exiting_or_using_dataclass_does_not_stop_start(views, tmp_path) -> None:
    from aas_editor.views.plugins import loadPlugins

    write(tmp_path, "a_exit.py", "import sys\nsys.exit(0)\n")
    write(tmp_path, "b_dataclass.py", "from dataclasses import dataclass\n\n"
                                      "@dataclass\nclass Row:\n    name: str\n")
    errors = loadPlugins(tmp_path)
    assert [file.name for file, _ in errors] == ["a_exit.py"]


def test_failing_match_hides_only_that_view(views, caplog) -> None:
    from aas_editor.views import ItemView, registerView, specificViews

    @registerView
    class Broken(ItemView):
        name = "Broken"

        @staticmethod
        def match(obj) -> int:
            raise KeyError("plugin bug")

    assert Broken not in specificViews(object())
    assert "plugin bug" in caplog.text


@pytest.mark.parametrize("failing", ["createWidget", "showItem"])
def test_failing_view_shows_its_error(
        views, pack, caplog, failing) -> None:  # noqa: F811
    from PyQt6.QtWidgets import QLabel

    from aas_editor.views import ItemView, registerView
    from aas_editor_test.test_item_views import phoneIndex
    from aas_editor.widgets.tab import ItemPane
    from aas_editor_test.test_performance import newPackTreeView

    @registerView
    class Broken(ItemView):
        name = "Broken"

        @staticmethod
        def match(obj) -> int:
            return 1000

        def createWidget(self, parent):
            if failing == "createWidget":
                raise KeyError("plugin bug")
            return QLabel(parent)

        def showItem(self, index) -> None:
            raise KeyError("plugin bug")

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    pane = ItemPane()
    pane.keep = tree
    pane.openItem(phoneIndex(pane, pack))
    pane.viewTabs.setCurrentWidget(pane.specificPage)  # no error box
    shown = pane.specificStack.currentWidget()
    assert isinstance(shown, QLabel) and "plugin bug" in shown.text()
    assert "plugin bug" in caplog.text
