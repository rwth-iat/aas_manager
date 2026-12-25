"""Theme files: images exist, texts are readable on their background (WCAG)."""
# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import re
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QIcon, QPalette

THEMES = Path(__file__).parent.parent / "aas_editor" / "themes"
NAMES = ["dark", "light", "grey"]
TEXT, LARGE_OR_DISABLED = 4.5, 2.8


def contrast(a: QColor, b: QColor) -> float:
    def luminance(color: QColor) -> float:
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                 for c in (color.redF(), color.greenF(), color.blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


def over(top: QColor, base: QColor) -> QColor:
    """The colour seen where a half-transparent one is painted on base."""
    alpha = top.alphaF()
    return QColor.fromRgbF(*(t * alpha + b * (1 - alpha) for t, b in zip(
        top.getRgbF()[:3], base.getRgbF()[:3])))


@pytest.fixture(params=NAMES)
def theme(request, qapp):
    from aas_editor.settings.colors import useTheme
    from aas_editor.utils.util import toggleStylesheet

    sheet, palette = qapp.styleSheet(), qapp.palette()
    useTheme(request.param)
    toggleStylesheet(str(THEMES / f"{request.param}.qss"))
    yield request.param
    qapp.setStyleSheet(sheet)
    useTheme("grey")
    qapp.setPalette(palette)


@pytest.mark.parametrize("name", NAMES)
def test_theme_images_exist(name: str) -> None:
    qss = (THEMES / f"{name}.qss").read_text()
    images = re.findall(r"url\((?:themes:)?([^)]+)\)", qss)
    assert images
    assert [i for i in images if not (THEMES / i).is_file()] == []


def textAndBackground(widget) -> tuple:
    widget.ensurePolished()
    palette = widget.palette()
    return (palette.color(widget.foregroundRole()),
            palette.color(widget.backgroundRole()))


def test_texts_are_readable(theme: str) -> None:
    from PyQt6.QtWidgets import QCheckBox, QLabel, QLineEdit, QPlainTextEdit

    for cls in (QLabel, QCheckBox, QLineEdit, QPlainTextEdit):
        widget = cls()
        assert contrast(*textAndBackground(widget)) >= TEXT, cls
        widget.setEnabled(False)
        assert contrast(*textAndBackground(widget)) >= LARGE_OR_DISABLED, cls


def test_message_labels_are_readable(theme: str) -> None:
    from PyQt6.QtWidgets import QLabel

    normal = textAndBackground(QLabel())[0]
    for role in ("error", "hint"):
        label = QLabel()
        label.setProperty("textRole", role)
        text, background = textAndBackground(label)
        assert text != normal, role
        assert contrast(text, background) >= 4, role


def test_tooltip_is_readable(theme: str, qapp) -> None:
    from PyQt6.QtWidgets import QToolTip, QWidget

    window = QWidget()
    window.show()
    QToolTip.showText(QPoint(5, 5), "help", window)
    [tip] = [w for w in qapp.topLevelWidgets()
             if w.metaObject().className() == "QTipLabel" and w.isVisible()]
    assert contrast(*textAndBackground(tip)) >= TEXT
    QToolTip.hideText()


def test_tree_colours_are_readable(theme: str) -> None:
    from PyQt6.QtWidgets import QTreeView
    from aas_editor.settings.colors import HIGHLIGHT_YELLOW, ICON_BLUE, textColors

    tree = QTreeView()
    tree.ensurePolished()
    palette = tree.palette()
    base = palette.color(QPalette.ColorRole.Base)
    text = palette.color(QPalette.ColorRole.Text)
    assert contrast(text, over(HIGHLIGHT_YELLOW, base)) >= 3.5
    for color in textColors():
        assert contrast(color, base) >= TEXT
    assert contrast(ICON_BLUE, base) >= 2.7
    selected = palette.color(QPalette.ColorRole.Highlight)
    assert contrast(palette.color(QPalette.ColorRole.HighlightedText),
                    selected) >= 4


def test_links_follow_the_theme(theme: str, qapp) -> None:
    from aas_editor.views.card import Card

    card = Card(None)
    card.setHtml("<a href='https://example.com'>link</a>")
    cursor = card.textCursor()
    cursor.movePosition(cursor.MoveOperation.Right)
    link = cursor.charFormat().foreground().color()
    card.ensurePolished()
    assert contrast(link, card.palette().color(QPalette.ColorRole.Base)) >= TEXT


def test_links_on_screen_take_the_colour_of_a_new_theme(qapp) -> None:
    from aas_editor.editorApp import EditorApp
    from aas_editor.settings.colors import textColors
    from aas_editor.update_check import Release
    from aas_editor.views.card import Card

    def hasLinkColour(widget) -> bool:
        image = widget.grab().toImage()
        wanted = textColors().link
        return any(image.pixelColor(x, y) == wanted
                   for x in range(image.width()) for y in range(image.height()))

    window = EditorApp()
    window.toggleTheme("dark")
    card = Card(window)
    card.setHtml("<h1><a href='https://example.com'>████</a></h1>")
    card.resize(200, 100)
    window.showUpdateResult(Release("99.0", "https://example.com"), manual=False)
    label = window._updateLabel
    label.setText("<h1><a href='https://example.com'>████</a></h1>")
    for theme in ("dark", "light", "grey"):
        window.toggleTheme(theme)
        assert hasLinkColour(card) and hasLinkColour(label), theme
    window.close()


def test_long_type_shorts_fit_in_their_icon(qapp) -> None:
    from aas_editor.settings.icons import getCharsIcon

    image = getCharsIcon("SMC").pixmap(48, 48).toImage()
    edge = [image.pixelColor(image.width() - 1, y).alpha()
            for y in range(image.height())]
    assert max(edge) < 128  # "C" is not cut off at the right


def test_rows_of_a_type_share_their_icon(qapp) -> None:
    """Drawn for each row, icons took 2.7 s per 100 000 rows."""
    from aas_editor.settings.icons import getCharsIcon

    assert getCharsIcon("Prop") is getCharsIcon("Prop")


def test_icon_of_selected_row_differs(qapp) -> None:
    from aas_editor.settings.icons import getCharsIcon

    icon = getCharsIcon("SM")
    assert icon.pixmap(48, 48, QIcon.Mode.Selected).toImage() \
        != icon.pixmap(48, 48).toImage()


def test_icon_of_highlighted_menu_entry_keeps_its_background(theme: str) -> None:
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtWidgets import QMenu

    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor("transparent"))
    menu = QMenu()
    for name in ("first", "second"):
        menu.addAction(QIcon(pixmap), name)
    menu.popup(QPoint(0, 0))
    menu.setActiveAction(menu.actions()[0])
    image = menu.grab().toImage()

    def behindIcon(action) -> QColor:
        rect = menu.actionGeometry(action)
        return image.pixelColor(rect.left() + 14, rect.center().y())

    first, second = menu.actions()
    assert behindIcon(first) == behindIcon(second)
    menu.close()


def test_message_box_buttons_show_their_text(theme: str) -> None:
    from PyQt6.QtWidgets import QPushButton
    from aas_editor.widgets.messsageBoxes import ErrorMessageBox

    box = ErrorMessageBox(None)
    box.setText("Error")
    box.setDetailedText("details")
    box.show()
    for button in box.findChildren(QPushButton):
        text = button.fontMetrics().horizontalAdvance(button.text())
        assert button.width() >= text, button.text()


def test_icon_only_buttons_have_a_tooltip(qapp) -> None:
    from PyQt6.QtWidgets import QLineEdit, QToolButton
    from aas_editor.editorApp import EditorApp
    from aas_editor.widgets.buttons import CloseButton

    window = EditorApp()
    buttons = [b for b in window.findChildren(QToolButton)
               if not b.icon().isNull()
               and not isinstance(b.parent(), QLineEdit)  # Qt's clear button
               and not b.objectName().startswith("qt_")]  # overflow arrows
    assert buttons
    assert [b for b in buttons if not b.toolTip()] == []
    assert CloseButton().toolTip()
    window.close()


def test_stored_files_have_the_icon_of_their_type(qapp, tmp_path) -> None:
    from aas_editor.models.item_standard import StandardItem
    from aas_editor.package import StoredFile
    from aas_editor.settings.icons import MIME_IMAGE_ICON, MIME_PDF_ICON, \
        initialize_all_icons

    initialize_all_icons()

    for name, icon in (("a.pdf", MIME_PDF_ICON), ("a.png", MIME_IMAGE_ICON)):
        item = StandardItem(StoredFile(filePath=str(tmp_path / name)), parent=None)
        assert item.icon.cacheKey() == icon.cacheKey()


def test_settings_dialog_opens_high_enough(qapp) -> None:
    from aas_editor.widgets.settingWidgets import SettingsDialog

    dialog = SettingsDialog()
    dialog.show()
    assert dialog.height() >= dialog.heightForWidth(dialog.width())


def test_fields_of_edit_dialogs_use_the_width(qapp) -> None:
    """On macOS form fields keep their narrow default width unless told so."""
    from PyQt6.QtWidgets import QFormLayout
    from aas_editor.widgets.groupBoxes import GroupBox

    assert GroupBox(str).layout().fieldGrowthPolicy() \
        == QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow


def test_theme_change_survives_closed_windows() -> None:
    """Python deletes a closed window some time later: not while Qt goes through
    all widgets to restyle them. In its own process, as it used to crash."""
    from aas_editor_test.test_open_async import runInSubprocess

    result = runInSubprocess(
        "import gc\n"
        "from PyQt6.QtWidgets import QLabel, QWidget\n"
        "from aas_editor.utils.util import toggleStylesheet\n"
        "gc.disable()  # it runs when this test says so\n"
        f"theme = {str(THEMES / 'grey.qss')!r}\n"
        "toggleStylesheet(theme)\n"
        "class Collecting(QWidget):\n"
        "    def changeEvent(self, event):\n"
        "        gc.collect()\n"
        "windows = [Collecting() for _ in range(20)]\n"
        "for window in windows:\n"
        "    window.show()\n"
        "for _ in range(300):\n"
        "    closed = QWidget()\n"
        "    closed.label = QLabel('x', closed)\n"
        "    closed.itself = closed\n"
        "    closed.show()\n"
        "    closed.close()\n"
        "del closed\n"
        "toggleStylesheet(theme.replace('grey', 'dark'))\n"
        "print('OK')\n")
    assert "OK" in result.stdout, (result.returncode, result.stderr[-2000:])
