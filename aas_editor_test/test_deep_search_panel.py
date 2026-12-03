# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
from typing import List

import pytest
from PyQt6.QtCore import QModelIndex

from aas_editor_test.test_deep_search import objectsOf, pack  # noqa: F401  fixture
from aas_editor_test.test_open_async import waitUntil


@pytest.fixture
def panel(qapp, pack):  # noqa: F811
    from aas_editor.widgets.deep_search_panel import DeepSearchPanel

    panel = DeepSearchPanel(packs=lambda: [pack])
    panel.show()
    yield panel
    # Shown, a left panel is painted in later tests; its signal lambdas form a
    # cycle, so the garbage collector may delete it in the middle of a paint
    panel.close()


def runSearch(qapp, panel, text: str) -> None:
    done = []
    panel.searchFinished.connect(lambda: done.append(True))
    panel.searchLine.setText(text)
    assert waitUntil(qapp, lambda: done, timeout=5)


def rows(model, parent=QModelIndex()) -> List[str]:
    return [model.index(r, 0, parent).data() for r in range(model.rowCount(parent))]


def test_results_grouped_by_file_object_field(qapp, panel, pack) -> None:  # noqa: F811
    runSearch(qapp, panel, "241")
    model = panel.resultsView.model()
    [fileRow] = rows(model)
    assert pack.name in fileRow
    fileIndex = model.index(0, 0)
    assert rows(model, fileIndex) == ["Contact › Info › Phone"]
    assert rows(model, model.index(0, 0, fileIndex)) == ["value: +49 241 80 phone"]
    assert panel.summaryLabel.text() == "1 result in 1 object"


def test_match_is_highlighted(qapp, panel) -> None:
    from aas_editor.widgets.deep_search_panel import HTML_ROLE

    runSearch(qapp, panel, "241")
    model = panel.resultsView.model()
    field = model.index(0, 0, model.index(0, 0, model.index(0, 0)))
    assert "<b" in field.data(HTML_ROLE) and ">241</b>" in field.data(HTML_ROLE)


def test_summary_counts_results_objects_and_files(qapp, panel) -> None:
    runSearch(qapp, panel, "phone")
    assert panel.summaryLabel.text() == "5 results in 2 objects"


def test_options_and_field_filter(qapp, panel) -> None:
    panel.fieldsLine.setText("id_short")
    runSearch(qapp, panel, "phone")
    assert panel.summaryLabel.text() == "2 results in 2 objects"
    panel.caseBtn.setChecked(True)
    runSearch(qapp, panel, "PHONE")
    assert panel.summaryLabel.text() == "No results"


def test_invalid_regex_is_reported(qapp, panel) -> None:
    panel.regexBtn.setChecked(True)
    runSearch(qapp, panel, "(")
    assert panel.summaryLabel.text().startswith("Invalid regular expression")
    assert panel.resultsView.model().rowCount() == 0


def test_limit_is_reported(qapp, panel) -> None:
    panel.limit = 2
    runSearch(qapp, panel, "e")
    assert panel.summaryLabel.text().startswith("Showing first 2 results")


def test_only_latest_search_is_shown(qapp, panel) -> None:
    panel.searchLine.setText("phone")
    runSearch(qapp, panel, "241")
    assert panel.summaryLabel.text() == "1 result in 1 object"
    qapp.processEvents()
    assert panel.summaryLabel.text() == "1 result in 1 object"


def test_empty_search_clears(qapp, panel) -> None:
    runSearch(qapp, panel, "phone")
    runSearch(qapp, panel, "")
    assert panel.resultsView.model().rowCount() == 0
    assert panel.summaryLabel.text() == ""


def test_changes_mark_results_outdated(qapp, panel) -> None:
    runSearch(qapp, panel, "phone")
    assert panel.outdatedBtn.isHidden()
    panel.markOutdated()
    assert not panel.outdatedBtn.isHidden()
    done = []
    panel.searchFinished.connect(lambda: done.append(True))
    panel.outdatedBtn.click()
    assert waitUntil(qapp, lambda: done, timeout=5)
    assert panel.outdatedBtn.isHidden()


def test_activating_field_reports_object_and_field(
        qapp, panel, pack) -> None:  # noqa: F811
    runSearch(qapp, panel, "241")
    activated = []
    panel.resultActivated.connect(
        lambda objects, field: activated.append((objects, field)))
    model = panel.resultsView.model()
    fieldRow = model.index(0, 0, model.index(0, 0, model.index(0, 0)))
    panel.resultsView.doubleClicked.emit(fieldRow)
    [(objects, field)] = activated
    assert objects[-1] is objectsOf(pack)["phone"]
    assert field == ("value",)


@pytest.mark.parametrize("path, label", [
    (("value",), "value"),
    (("semantic_id", "key", "Key 0", "value"), "semantic_id › … › value"),
    (("description", "DictItem 0"), "description"),
    (("embedded_data_specifications", "EmbeddedDataSpecification 0",
      "data_specification_content", "definition", "DictItem 1"),
     "embedded_data_specifications › … › definition"),
])
def test_field_label_is_short_and_keeps_match_visible(qapp, path, label) -> None:
    from aas_editor.widgets.deep_search_panel import fieldLabel

    assert fieldLabel(path) == label


def test_click_previews_and_double_click_activates(
        qapp, panel, pack) -> None:  # noqa: F811
    runSearch(qapp, panel, "241")
    selected, activated = [], []
    panel.resultSelected.connect(lambda objects, field: selected.append(field))
    panel.resultActivated.connect(lambda objects, field: activated.append(field))
    model = panel.resultsView.model()
    objectRow = model.index(0, 0, model.index(0, 0))
    panel.resultsView.clicked.emit(objectRow)
    panel.resultsView.doubleClicked.emit(objectRow)
    assert selected == [()] and activated == [()]  # object row: no field


def test_unexpected_search_error_is_shown(qapp, panel, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise TypeError("odd object")
    monkeypatch.setattr("aas_editor.widgets.deep_search_panel.deepSearch", broken)
    runSearch(qapp, panel, "x")  # finishes instead of staying on "Searching…"
    assert "odd object" in panel.summaryLabel.text()
