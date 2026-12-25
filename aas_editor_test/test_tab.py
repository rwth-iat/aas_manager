# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from PyQt6.QtCore import Qt


def newPane(qapp):
    from aas_editor.widgets.tab import ItemPane

    pane = ItemPane()
    pane.resize(550, 300)
    pane.show()
    qapp.processEvents()
    return pane


def test_path_bar_gets_rest_of_bottom_row(qapp) -> None:
    pane = newPane(qapp)
    rest = pane.width() - pane.navBar.width() - pane.objTypeLine.width()
    assert pane.pathBar.width() >= rest - 20  # layout spacing


def test_bottom_row_holds_history_path_and_type(qapp) -> None:
    pane = newPane(qapp)
    assert pane.navBar.actions() == [pane.backAct, pane.forwardAct]
    tabsBottom = pane.viewTabs.geometry().bottom()
    for widget in (pane.navBar, pane.pathBar, pane.objTypeLine):
        assert widget.mapTo(pane, widget.rect().topLeft()).y() > tabsBottom
    typeLine = pane.objTypeLine
    assert typeLine.mapTo(pane, typeLine.rect().topLeft()).x() + typeLine.width() \
        >= pane.width() - 5


def pathModel():
    from PyQt6.QtGui import QIcon, QPixmap, QStandardItem, QStandardItemModel

    pixmap = QPixmap(16, 16)
    pixmap.fill()
    model = QStandardItemModel()
    parent = model.invisibleRootItem()
    for name in ["file.aasx", "Submodel", "Collection", "Property"]:
        # Like a real file node, the root has no icon
        item = QStandardItem(name) if parent is model.invisibleRootItem() \
            else QStandardItem(QIcon(pixmap), name)
        parent.appendRow(item)
        parent = item
    return model, parent.index()


def test_path_bar_shows_one_segment_per_level(qapp) -> None:
    from aas_editor.widgets.tab import PathBar

    model, leaf = pathModel()
    bar = PathBar()
    bar.setIndex(leaf)
    assert [b.text() for b in bar.segments] == \
        ["file.aasx", "Submodel", "Collection", "Property"]
    bar.setIndex(leaf.parent())
    assert [b.text() for b in bar.segments] == ["file.aasx", "Submodel", "Collection"]


def test_path_bar_shows_ampersand(qapp) -> None:
    from PyQt6.QtGui import QStandardItem, QStandardItemModel

    from aas_editor.widgets.tab import PathBar

    model = QStandardItemModel()
    model.appendRow(QStandardItem("https://example.com/?a=1&b=2"))
    bar = PathBar()
    bar.resize(1000, 30)
    bar.setIndex(model.index(0, 0))
    [segment] = bar.segments
    assert segment.text() == "https://example.com/?a=1&&b=2"  # && is drawn as &


def test_path_bar_tooltip_shows_markup_as_text(qapp) -> None:
    from PyQt6.QtGui import QStandardItem, QStandardItemModel, QTextDocument

    from aas_editor.widgets.tab import PathBar

    model = QStandardItemModel()
    model.appendRow(QStandardItem("a<b>c"))
    bar = PathBar()
    bar.resize(1000, 30)
    bar.setIndex(model.index(0, 0))
    [segment] = bar.segments
    shown = QTextDocument()
    shown.setHtml(segment.toolTip())
    assert shown.toPlainText() == segment.text() == "a<b>c"


def test_click_on_segment_emits_its_item(qapp) -> None:
    from aas_editor.widgets.tab import PathBar

    model, leaf = pathModel()
    bar = PathBar()
    bar.setIndex(leaf)
    clicked = []
    bar.itemClicked.connect(clicked.append)
    bar.segments[1].click()
    assert clicked == [leaf.parent().parent()]


def test_narrow_path_bar_collapses_leading_segments_to_icons(qapp) -> None:
    from PyQt6.QtWidgets import QToolButton

    from aas_editor.widgets.tab import PathBar

    model, leaf = pathModel()
    bar = PathBar()
    bar.setIndex(leaf)
    bar.resize(bar.sizeHint().width() - 100, 30)
    bar.show()
    qapp.processEvents()
    styles = [b.toolButtonStyle() for b in bar.segments]
    assert bar.segments[0].text() == "…"  # no icon to show
    assert bar.segments[0].toolTip() == "file.aasx"
    assert styles[1] == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert styles[-1] == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    bar.resize(bar.sizeHint().width() + 500, 30)
    qapp.processEvents()
    assert all(b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
               for b in bar.segments)
    assert bar.segments[0].text() == "file.aasx"


def test_too_narrow_path_bar_elides_last_name(qapp) -> None:
    from aas_editor.widgets.tab import PathBar

    model, leaf = pathModel()
    bar = PathBar()
    bar.setIndex(leaf)
    bar.resize(170, 30)  # all leading segments collapsed: 190 px
    bar.show()
    qapp.processEvents()
    last = bar.segments[-1]
    assert last.text().endswith("…") and last.text() != "…"
    assert bar.layout().sizeHint().width() <= bar.width()


def test_path_bar_skips_group_nodes_like_submodels(qapp) -> None:
    from basyx.aas import model as aas
    from PyQt6.QtGui import QStandardItem, QStandardItemModel

    from aas_editor.settings import OBJECT_ROLE
    from aas_editor.widgets.tab import PathBar

    model = QStandardItemModel()
    operation = QStandardItem("op")
    operation.setData(aas.Operation(id_short="op"), OBJECT_ROLE)
    group = QStandardItem("input_variable")  # pack view attr of Operation
    prop = QStandardItem("Prop")
    model.appendRow(operation)
    operation.appendRow(group)
    group.appendRow(prop)
    bar = PathBar()
    bar.setIndex(prop.index())
    assert [b.text() for b in bar.segments] == ["op", "Prop"]
    bar.setIndex(group.index())  # the open item itself is always shown
    assert [b.text() for b in bar.segments] == ["op", "input_variable"]
