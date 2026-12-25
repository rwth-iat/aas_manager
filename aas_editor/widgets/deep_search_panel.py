#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Search panel for all fields of all objects, like the VS Code search view."""
import html
import logging
import re
import threading
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QModelIndex, QObject, QSize, Qt, QTimer, pyqtBoundSignal, \
    pyqtSignal
from PyQt6.QtGui import QAbstractTextDocumentLayout, QIcon, QKeySequence, QPainter, \
    QPalette, QShortcut, QStandardItem, QStandardItemModel, QTextDocument
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStyle, \
    QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QTreeView, QVBoxLayout, \
    QWidget

from aas_editor import settings
from aas_editor.models.deep_search import DEFAULT_LIMIT, FieldHit, SearchResult, \
    deepSearch
from aas_editor.package import Package, StoredFile
from aas_editor.settings.icons import CASE_ICON, REGEX_ICON, getCharsIcon
from aas_editor.utils.util import plainTip
from aas_editor.utils.util_type import getTypeName
from aas_editor.widgets.editWidgets import LineEdit

HTML_ROLE = Qt.ItemDataRole.UserRole + 1001  # field row text with marked matches
HIT_ROLE = Qt.ItemDataRole.UserRole + 1002  # (objects, field path) of a field row
SNIPPET_BEFORE = 25  # characters of context before the first match
SNIPPET_LENGTH = 120


class _Worker(QObject):
    """Runs one search in a thread; reports in the GUI thread."""
    finished = pyqtSignal(int, object)  # generation, SearchResult or ValueError


class DeepSearchPanel(QWidget):
    searchFinished = pyqtSignal()
    resultSelected = pyqtSignal(tuple, tuple)  # objects, field path (() = object)
    resultActivated = pyqtSignal(tuple, tuple)  # double click or Enter

    def __init__(self, packs: Callable[[], List[Package]],
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self.packs = packs
        self.limit = DEFAULT_LIMIT
        self._generation = 0  # a newer search makes older results stale
        self._worker = _Worker(self)
        self._worker.finished.connect(self._showResult)
        self._icons: Dict[str, QIcon] = {}

        self.searchLine = LineEdit(self, placeholderText="Search in all fields")
        self.searchLine.setClearButtonEnabled(True)
        self.caseBtn = self._toggle(CASE_ICON, "Match case")
        self.wordBtn = self._toggle(getCharsIcon("ab"), "Match whole word")
        self.regexBtn = self._toggle(REGEX_ICON, "Use regular expression")
        self.fieldsLine = LineEdit(
            self, placeholderText="Fields to include, e.g. value, semantic*")
        self.fieldsLine.setClearButtonEnabled(True)
        self.summaryLabel = QLabel(self, textFormat=Qt.TextFormat.PlainText)
        self.outdatedBtn = QPushButton("Files changed: refresh results", self,
                                       clicked=self.search, flat=True)
        self.outdatedBtn.hide()
        self.resultsView = QTreeView(self, headerHidden=True, uniformRowHeights=True)
        self.resultsView.setModel(QStandardItemModel(self.resultsView))
        self.resultsView.setItemDelegate(_HtmlDelegate(self.resultsView))
        self.resultsView.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.resultsView.clicked.connect(
            lambda index: self._emitHit(index, self.resultSelected))
        # Not 'activated': on macOS that is Cmd+O, not double click or Enter
        self.resultsView.doubleClicked.connect(
            lambda index: self._emitHit(index, self.resultActivated))
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QShortcut(QKeySequence(key), self.resultsView,
                      context=Qt.ShortcutContext.WidgetShortcut,
                      activated=lambda: self._emitHit(self.resultsView.currentIndex(),
                                                      self.resultActivated))

        # Typing restarts the timer: one search after a pause, not one per key
        self.searchTimer = QTimer(self, singleShot=True, interval=300,
                                  timeout=self.search)
        for line in (self.searchLine, self.fieldsLine):
            line.textChanged.connect(self.searchTimer.start)
        for btn in (self.caseBtn, self.wordBtn, self.regexBtn):
            btn.toggled.connect(self.search)
        self._initLayout()

    def _toggle(self, icon: QIcon, tip: str) -> QToolButton:
        btn = QToolButton(self, icon=icon, toolTip=tip, checkable=True, autoRaise=True)
        btn.setIconSize(QSize(18, 18))
        return btn

    def _initLayout(self) -> None:
        queryLayout = QHBoxLayout()
        queryLayout.setSpacing(0)
        for widget in (self.searchLine, self.caseBtn, self.wordBtn, self.regexBtn):
            queryLayout.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 0)
        layout.setSpacing(2)
        layout.addLayout(queryLayout)
        layout.addWidget(self.fieldsLine)
        layout.addWidget(self.summaryLabel)
        layout.addWidget(self.outdatedBtn)
        layout.addWidget(self.resultsView)

    def focusSearch(self) -> None:
        self.searchLine.setFocus()
        self.searchLine.selectAll()

    def markOutdated(self) -> None:
        """Files were edited after the search: offer to search again."""
        if self.searchLine.text():
            self.outdatedBtn.show()

    def search(self) -> None:
        self.searchTimer.stop()
        self._generation += 1
        generation = self._generation
        self.outdatedBtn.hide()
        pattern = self.searchLine.text()
        if not pattern:
            self._showResult(generation, SearchResult())
            return
        self.summaryLabel.setText("Searching…")
        kwargs = dict(matchCase=self.caseBtn.isChecked(),
                      wholeWord=self.wordBtn.isChecked(),
                      regExp=self.regexBtn.isChecked(),
                      fields=self.fieldsLine.text(), limit=self.limit,
                      cancelled=lambda: generation != self._generation)
        packs = list(self.packs())

        def run() -> None:
            try:
                result = deepSearch(packs, pattern, **kwargs)
            except (ValueError, RuntimeError) as e:  # RuntimeError: edited meanwhile
                result = e
            except Exception as e:  # else the panel would wait forever
                logging.exception("Search failed")
                result = Exception(f"Search failed: {e}")
            self._worker.finished.emit(generation, result)

        threading.Thread(target=run, daemon=True).start()

    def _showResult(self, generation: int,
                    result: SearchResult | ValueError) -> None:
        if generation != self._generation:
            return  # a newer search is running
        model: QStandardItemModel = self.resultsView.model()
        model.clear()
        if isinstance(result, Exception):
            self.summaryLabel.setText(str(result))
        else:
            self._fillModel(model, result)
            self.summaryLabel.setText(self._summary(result))
            self.resultsView.expandAll()
        self.searchFinished.emit()

    def _summary(self, result: SearchResult) -> str:
        if not self.searchLine.text():
            return ""
        if not result.objects:
            return "No results"
        files = len({objHits.objects[0] for objHits in result.objects})
        text = f"{plural(result.count, 'result')} in " \
               f"{plural(len(result.objects), 'object')}"
        if files > 1:
            text = f"{text}, {plural(files, 'file')}"
        if result.truncated:
            text = f"Showing first {plural(result.count, 'result')}: refine the " \
                   f"search ({text})"
        return text

    def _fillModel(self, model: QStandardItemModel, result: SearchResult) -> None:
        fileItems: Dict[int, QStandardItem] = {}
        for objHits in result.objects:
            pack = objHits.objects[0]
            if id(pack) not in fileItems:
                fileItem = QStandardItem(pack.name)
                fileItem.setToolTip(plainTip(str(pack.file)))
                model.appendRow(fileItem)
                fileItems[id(pack)] = fileItem
            obj = objHits.objects[-1]
            path = " › ".join(objectName(o) for o in objHits.objects[1:])
            objItem = QStandardItem(self._icon(obj), path or objectName(pack))
            objItem.setData((objHits.objects, ()), HIT_ROLE)
            fileItems[id(pack)].appendRow(objItem)
            for hit in objHits.fields:
                fieldItem = QStandardItem(f"{fieldLabel(hit.field)}: {hit.text}")
                fieldItem.setData(_snippetHtml(hit), HTML_ROLE)
                fieldItem.setData((objHits.objects, hit.field), HIT_ROLE)
                fieldItem.setToolTip(
                    plainTip(f"{' › '.join(hit.field)}\n{hit.text}"))
                objItem.appendRow(fieldItem)

    def _icon(self, obj: object) -> QIcon:
        short = next((s for cls, s in settings.TYPE_SHORTS_DICT.items()
                      if isinstance(obj, cls)), None)
        if short is None:
            return QIcon()
        if short not in self._icons:
            self._icons[short] = getCharsIcon(short)
        return self._icons[short]

    @staticmethod
    def _emitHit(index: QModelIndex, signal: pyqtBoundSignal) -> None:
        hit = index.data(HIT_ROLE)
        if hit:
            signal.emit(*hit)


def plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}".replace(",", " ")


def objectName(obj: object) -> str:
    """idShort, id or file name: how results name an object."""
    if isinstance(obj, (Package, StoredFile)):
        return obj.name
    idShort = getattr(obj, "id_short", None) or ""
    if idShort.startswith("generated_submodel_list_hack_"):  # basyx: item of a list
        return getTypeName(type(obj))  # as in the file tree
    return idShort or getattr(obj, "id", None) or str(obj)


_INDEX_ROW = re.compile(r"\w+ \d+")  # list/dict rows of the detail tab: "Key 0"


def fieldLabel(path: Tuple[str, ...]) -> str:
    """Short field name that leaves room for the match.

    For example 'semantic_id › … › value'.
    """
    names = [name for name in path if not _INDEX_ROW.fullmatch(name)] or list(path)
    if len(names) > 2:
        return f"{names[0]} › … › {names[-1]}"
    return " › ".join(names)


def _snippetHtml(hit: FieldHit) -> str:
    """'field: …text…' with matches in bold, cut around the first match."""
    start = max(0, hit.spans[0][0] - SNIPPET_BEFORE)
    end = min(len(hit.text), start + SNIPPET_LENGTH)
    parts, pos = [], start
    for spanStart, spanEnd in hit.spans:
        if spanStart >= end:
            break
        spanStart, spanEnd = max(spanStart, pos), min(spanEnd, end)
        parts.append(html.escape(hit.text[pos:spanStart]))
        parts.append(f"<b style='background-color: rgba(255, 200, 0, 0.45)'>"
                     f"{html.escape(hit.text[spanStart:spanEnd])}</b>")
        pos = spanEnd
    parts.append(html.escape(hit.text[pos:end]))
    prefix = "…" if start else ""
    suffix = "…" if end < len(hit.text) else ""
    field = html.escape(fieldLabel(hit.field))
    text = f"{prefix}{''.join(parts)}{suffix}"
    return f"<span style='opacity: 0.7'>{field}:</span> {text}"


class _HtmlDelegate(QStyledItemDelegate):
    """Paints rows that have HTML_ROLE as rich text (bold matches)."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,
              index: QModelIndex) -> None:
        html_ = index.data(HTML_ROLE)
        if html_ is None:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter,
                          opt.widget)
        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        doc.setDocumentMargin(0)
        doc.setHtml(html_)
        textRect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt,
                                        opt.widget)
        context = QAbstractTextDocumentLayout.PaintContext()
        selected = opt.state & QStyle.StateFlag.State_Selected
        role = QPalette.ColorRole.HighlightedText if selected \
            else QPalette.ColorRole.Text
        context.palette.setColor(QPalette.ColorRole.Text, opt.palette.color(role))
        painter.save()
        painter.translate(textRect.topLeft())
        painter.setClipRect(textRect.translated(-textRect.topLeft()))
        doc.documentLayout().draw(painter, context)
        painter.restore()
