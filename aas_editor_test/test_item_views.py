# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401

import pytest
from PyQt6.QtWidgets import QLabel

from aas_editor_test.test_deep_search import objectsOf, pack  # noqa: F401  fixture


@pytest.fixture
def views(qapp):
    """Registry with test views only; restored afterwards."""
    from aas_editor import views

    saved = list(views.SPECIFIC_VIEWS)
    views.SPECIFIC_VIEWS.clear()
    yield views
    views.SPECIFIC_VIEWS[:] = saved


def makeView(name: str, score: int, cls):
    from aas_editor.views import ItemView

    class TestView(ItemView):
        shown = []

        @staticmethod
        def match(obj) -> int:
            return score if isinstance(obj, cls) else 0

        def createWidget(self, parent):
            return QLabel(name, parent)

        def showItem(self, index) -> None:
            TestView.shown.append(index)

    TestView.name = name
    return TestView


def test_specific_views_sorted_by_match(views) -> None:
    from basyx.aas import model

    generic = views.registerView(makeView("Generic", 10, model.Property))
    special = views.registerView(makeView("Special", 100, model.Property))
    views.registerView(makeView("Other", 50, model.Submodel))
    prop = model.Property("P", model.datatypes.String)
    assert views.specificViews(prop) == [special, generic]
    assert views.specificViews(object()) == []


@pytest.fixture
def pane(qapp, pack):  # noqa: F811
    from aas_editor.widgets.tab import ItemPane
    from aas_editor_test.test_performance import newPackTreeView

    tree = newPackTreeView()
    tree.add_pack_to_tree(pack)
    from aas_editor.models.table_standard import history

    pane = ItemPane()
    pane.keep = tree
    pane.show()
    yield pane
    # A pane left with unapplied JSON asks about it (modal: hangs offscreen) on
    # an undo of a later test, as long as it hears the shared undo history
    history.replayed.disconnect(pane._onReplayed)
    pane.jsonView.revert()
    pane.close()


def indexOf(pane, objects):
    return pane.keep.indexOfObjects(objects)


def phoneIndex(pane, pack):  # noqa: F811
    o = objectsOf(pack)
    return indexOf(pane, (pack, o["submodel"], o["info"], o["phone"]))


def emailIndex(pane, pack):  # noqa: F811
    o = objectsOf(pack)
    return indexOf(pane, (pack, o["submodel"], o["email"]))


def test_view_tabs_detail_and_disabled_specific(
        views, pane, pack) -> None:  # noqa: F811
    pane.openItem(phoneIndex(pane, pack))
    tabs = pane.viewTabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == \
        ["Detail", "JSON", "Specific"]
    assert tabs.currentWidget() is pane.detailPage
    assert not tabs.isTabEnabled(tabs.indexOf(pane.specificPage))


def test_specific_view_shows_matching_object(views, pane, pack) -> None:  # noqa: F811
    from basyx.aas import model

    view = views.registerView(makeView("PropView", 10, model.Property))
    pane.openItem(phoneIndex(pane, pack))
    tabs = pane.viewTabs
    assert tabs.isTabEnabled(tabs.indexOf(pane.specificPage))
    tabs.setCurrentWidget(pane.specificPage)
    assert pane.specificView().__class__ is view
    assert view.shown[-1] == phoneIndex(pane, pack)


def test_chosen_specific_tab_survives_objects_without_view(views, pane,
                                                           pack) -> None:  # noqa: F811
    from basyx.aas import model

    views.registerView(makeView("PropView", 10, model.Property))
    o = objectsOf(pack)
    pane.openItem(phoneIndex(pane, pack))
    pane.viewTabs.setCurrentWidget(pane.specificPage)
    pane.openItem(indexOf(pane, (pack, o["submodel"])))  # no specific view
    assert pane.viewTabs.currentWidget() is pane.detailPage
    pane.openItem(emailIndex(pane, pack))  # Property again
    assert pane.viewTabs.currentWidget() is pane.specificPage


def test_specific_view_follows_edits_elsewhere(views, pane, pack) -> None:  # noqa: F811
    from basyx.aas import model
    from PyQt6.QtCore import Qt

    from aas_editor.settings.app_settings import ADD_ITEM_ROLE

    view = views.registerView(makeView("SubmodelView", 10, model.Submodel))
    submodel = indexOf(pane, (pack, objectsOf(pack)["submodel"]))
    pane.openItem(submodel)
    pane.viewTabs.setCurrentWidget(pane.specificPage)
    tree = pane.keep.model()

    def refreshed(role, index, value) -> bool:
        view.shown.clear()
        assert tree.setData(index, value, role)
        return bool(view.shown)

    new = model.Property("Phone", model.datatypes.String, value="new")
    assert refreshed(Qt.ItemDataRole.EditRole, phoneIndex(pane, pack), new)
    assert refreshed(ADD_ITEM_ROLE, submodel,
                     model.Property("Fax", model.datatypes.String))
    other = indexOf(pane, (pack, objectsOf(pack)["cd"]))
    changed = model.ConceptDescription("urn:example:cd:phone", id_short="Other")
    assert not refreshed(Qt.ItemDataRole.EditRole, other, changed)


def test_several_matches_offer_choice(views, pane, pack) -> None:  # noqa: F811
    from basyx.aas import model

    views.registerView(makeView("Generic", 10, model.Property))
    special = views.registerView(makeView("Special", 100, model.Property))
    pane.openItem(phoneIndex(pane, pack))
    pane.viewTabs.setCurrentWidget(pane.specificPage)
    combo = pane.specificChoice
    assert not combo.isHidden()
    assert [combo.itemText(i) for i in range(combo.count())] == ["Special", "Generic"]
    assert pane.specificView().__class__ is special
    combo.setCurrentIndex(1)
    assert pane.specificView().name == "Generic"


def test_replaced_object_keeps_the_chosen_view(views, pane, pack) -> None:  # noqa: F811
    from basyx.aas import model
    from PyQt6.QtCore import Qt

    views.registerView(makeView("Generic", 10, model.Property))
    views.registerView(makeView("Special", 100, model.Property))
    pane.openItem(phoneIndex(pane, pack))
    pane.viewTabs.setCurrentWidget(pane.specificPage)
    pane.specificChoice.setCurrentIndex(1)
    new = model.Property("Phone2", model.datatypes.String, "1")
    assert pane.keep.model().setData(phoneIndex(pane, pack), new,
                                     Qt.ItemDataRole.EditRole)
    assert pane.packItemObj is new
    assert pane.specificView().name == "Generic"
    pane.openItem(emailIndex(pane, pack))  # another object: its best view
    assert pane.specificView().name == "Special"


def test_one_match_hides_choice(views, pane, pack) -> None:  # noqa: F811
    from basyx.aas import model

    views.registerView(makeView("PropView", 10, model.Property))
    pane.openItem(phoneIndex(pane, pack))
    assert pane.specificChoice.isHidden()


def test_back_and_forward(pane, pack) -> None:  # noqa: F811
    phone, email = phoneIndex(pane, pack), emailIndex(pane, pack)
    pane.openItem(phone)
    pane.openItem(email)
    pane.backAct.trigger()
    assert pane.packItem == phone
    pane.forwardAct.trigger()
    assert pane.packItem == email


def test_removed_object_empties_pane(pane, pack) -> None:  # noqa: F811
    from aas_editor.settings.app_settings import CLEAR_ROW_ROLE, NOT_GIVEN

    email = emailIndex(pane, pack)
    pane.openItem(email)
    model = pane.keep.sourceModel()
    sourceIndex = pane.keep.model().mapToSource(email)
    assert model.setData(sourceIndex, NOT_GIVEN, CLEAR_ROW_ROLE)
    assert not pane.packItem.isValid()
    assert pane.pathBar.segments == []  # the pane shows nothing, not a stale object


@pytest.fixture
def server():
    """Local web server; (address, requested paths)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    requested = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requested.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args) -> None:
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", requested
    httpd.shutdown()
    httpd.server_close()


def test_embedded_file_does_not_go_online(qapp, pane, pack, server) -> None:  # noqa: F811
    from basyx.aas import model

    from aas_editor_test.test_open_async import waitUntil

    address, requested = server
    page = f"<img src='{address}/image' onerror='document.title = \"done\"'>"
    o = objectsOf(pack)
    embedded = model.Blob("Page", "text/html", value=page.encode())
    link = model.File("Link", "text/html", value=f"{address}/link")
    o["submodel"].submodel_element.add(embedded)
    o["submodel"].submodel_element.add(link)
    pane.openItem(indexOf(pane, (pack, o["submodel"], embedded)))
    if not waitUntil(qapp, lambda: pane.mediaWidget.title() == "done", timeout=20):
        pytest.skip("Chromium shows no pages here")
    assert requested == []
    pane.openItem(indexOf(pane, (pack, o["submodel"], link)))  # a web address is
    assert waitUntil(qapp, lambda: "/link" in requested, timeout=20)


@pytest.mark.parametrize("size", [0, 1_500_000])  # as content, as a temp file
def test_blocked_web_content_can_be_loaded(qapp, pane, pack, server, size) -> None:  # noqa: F811
    from basyx.aas import model

    from aas_editor_test.test_open_async import waitUntil

    address, requested = server
    title = "onerror='document.title = \"done\"'"
    o = objectsOf(pack)
    online, other, local = [
        model.Blob(name, "text/html", value=f"{html}{' ' * size}".encode())
        for name, html in (("Online", f"<img src='{address}/image' {title}>"),
                           ("Other", f"<img src='{address}/other' {title}>"),
                           ("Local", "<title>done</title>"))]
    link = model.File("Link", "text/html", value=f"{address}/link")
    for element in (online, other, local, link):
        o["submodel"].submodel_element.add(element)

    def show(element) -> None:
        pane.openItem(indexOf(pane, (pack, o["submodel"], element)))

    def loaded() -> bool:
        return pane.mediaWidget.title() == "done"

    show(online)
    if not waitUntil(qapp, loaded, timeout=20):
        pytest.skip("Chromium shows no pages here")
    assert not pane.loadWebBtn.isHidden() and requested == []
    pane.loadWebBtn.click()
    assert waitUntil(qapp, lambda: "/image" in requested, timeout=20)
    assert pane.loadWebBtn.isHidden()

    show(other)  # the consent was for one file
    assert waitUntil(qapp, lambda: not pane.loadWebBtn.isHidden(), timeout=20)
    assert "/other" not in requested

    show(local)  # nothing blocked: nothing to ask
    assert waitUntil(qapp, loaded, timeout=20)
    assert pane.loadWebBtn.isHidden()

    show(link)  # a web address needs no button
    assert waitUntil(qapp, lambda: "/link" in requested, timeout=20)
    assert pane.loadWebBtn.isHidden()


def test_big_file_is_shown_by_its_file_name(pane, pack, monkeypatch) -> None:  # noqa: F811
    import io

    from basyx.aas import model

    o = objectsOf(pack)
    path = pack.fileStore.add_file("/aasx/a.wav", io.BytesIO(b"\xff" * 900_000),
                                   "audio/wav")
    sound = model.File("Sound", "audio/wav", value=path)
    o["submodel"].submodel_element.add(sound)
    loaded = []
    monkeypatch.setattr(pane.mediaWidget, "load", lambda url: loaded.append(url))
    pane.openItem(indexOf(pane, (pack, o["submodel"], sound)))
    assert loaded[0].fileName() == "a.wav"  # not "Sound": Chromium cannot show that


def test_leaving_a_media_file_stops_it(pane, pack, monkeypatch) -> None:  # noqa: F811
    from basyx.aas import model

    o = objectsOf(pack)
    sound = model.Blob("Sound", "audio/wav", value=b"RIFF")
    o["submodel"].submodel_element.add(sound)
    shown = []
    monkeypatch.setattr(pane.mediaWidget, "setContent", lambda *a: shown.append(a[0]))
    pane.openItem(indexOf(pane, (pack, o["submodel"], sound)))
    assert shown[-1] == b"RIFF"
    pane.openItem(phoneIndex(pane, pack))
    assert shown[-1] == b"" and pane.mediaViewWidget.isHidden()


def test_failed_media_save_asks_for_another_file(
        pane, pack, monkeypatch, tmp_path) -> None:  # noqa: F811
    from basyx.aas import model
    from PyQt6.QtWidgets import QFileDialog, QMessageBox

    o = objectsOf(pack)
    blob = model.Blob("Data", "text/plain", value=b"content")
    o["submodel"].submodel_element.add(blob)
    pane.openItem(indexOf(pane, (pack, o["submodel"], blob)))
    bad, good = tmp_path / "missing" / "a.txt", tmp_path / "a.txt"
    answers, offered, errors = [str(bad), str(good)], [], []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: errors.append(a))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _, title, file:
                        offered.append(file) or (answers.pop(0), ""))
    pane.saveMediaAsWithDialog(str(tmp_path))
    assert len(errors) == 1
    assert offered == [f"{tmp_path}/Data", str(bad)]
    assert good.read_bytes() == b"content"


def test_media_without_content_keeps_the_chosen_file(
        pane, monkeypatch, tmp_path) -> None:
    from PyQt6.QtWidgets import QMessageBox

    from aas_editor.models.item_standard import MediaContent

    monkeypatch.setattr(QMessageBox, "critical", lambda *a: None)
    file = tmp_path / "old.txt"
    file.write_text("old")
    link = MediaContent("https://example.com/a.pdf", "application/pdf")
    assert not pane.saveMedia(link, str(file))
    assert file.read_text() == "old"


def test_path_shows_new_name_after_rename(pane, pack) -> None:  # noqa: F811
    from PyQt6.QtCore import Qt

    from aas_editor.settings.app_settings import NAME_ROLE, VALUE_COLUMN

    pane.openItem(phoneIndex(pane, pack))
    attrs = pane.attrsTreeView.model()
    [row] = [r for r in range(attrs.rowCount())
             if attrs.index(r, 0).data(NAME_ROLE) == "id_short"]
    assert attrs.setData(attrs.index(row, VALUE_COLUMN), "Tel",
                         Qt.ItemDataRole.EditRole)
    assert pane.pathBar.segments[-1].toolTip() == "Tel"


def deleteRow(pane, index) -> None:
    from aas_editor.settings.app_settings import CLEAR_ROW_ROLE, NOT_GIVEN

    pane.keep.model().setData(index, NOT_GIVEN, CLEAR_ROW_ROLE)


def test_history_skips_removed_item(pane, pack) -> None:  # noqa: F811
    phone, email = phoneIndex(pane, pack), emailIndex(pane, pack)
    submodel = indexOf(pane, (pack, objectsOf(pack)["submodel"]))
    for index in (phone, submodel, email, submodel):
        pane.openItem(index)
    deleteRow(pane, email)
    pane.backAct.trigger()  # not to the submodel, which is shown already
    assert pane.packItem == phone
    assert not pane.backAct.isEnabled()


def test_back_is_off_when_all_earlier_items_are_removed(
        pane, pack) -> None:  # noqa: F811
    pane.openItem(emailIndex(pane, pack))
    pane.openItem(phoneIndex(pane, pack))
    deleteRow(pane, emailIndex(pane, pack))
    assert not pane.backAct.isEnabled()


def test_back_from_removed_item_leaves_no_forward(pane, pack) -> None:  # noqa: F811
    pane.openItem(emailIndex(pane, pack))
    pane.openItem(phoneIndex(pane, pack))
    deleteRow(pane, phoneIndex(pane, pack))
    pane.backAct.trigger()
    assert pane.packItem == emailIndex(pane, pack)
    assert not pane.forwardAct.isEnabled()


def test_rebuilt_row_stays_shown(pane, pack) -> None:  # noqa: F811
    """An edit of an ancestor rebuilds the rows below it: the object is still there."""
    from aas_editor.settings.app_settings import OBJECT_ROLE

    o = objectsOf(pack)
    pane.openItem(phoneIndex(pane, pack))
    info = indexOf(pane, (pack, o["submodel"], o["info"]))
    pane.keep.sourceModel().update(pane.keep.model().mapToSource(info))
    assert pane.packItem.isValid()
    assert pane.packItem.data(OBJECT_ROLE) is o["phone"]
    assert pane.pathBar.segments


def test_history_keeps_items_whose_rows_are_rebuilt(pane, pack) -> None:  # noqa: F811
    from aas_editor.settings.app_settings import OBJECT_ROLE

    o = objectsOf(pack)
    pane.openItem(phoneIndex(pane, pack))
    pane.openItem(emailIndex(pane, pack))
    info = indexOf(pane, (pack, o["submodel"], o["info"]))
    pane.keep.sourceModel().update(pane.keep.model().mapToSource(info))
    assert pane.backAct.isEnabled()
    pane.backAct.trigger()
    assert pane.packItem.data(OBJECT_ROLE) is o["phone"]
    # Below the rows rebuilt, as the shown object
    pane.keep.sourceModel().update(pane.keep.model().mapToSource(
        indexOf(pane, (pack, o["submodel"]))))
    assert pane.packItem.data(OBJECT_ROLE) is o["phone"]
    pane.forwardAct.trigger()
    assert pane.packItem.data(OBJECT_ROLE) is o["email"]


@pytest.mark.parametrize("value, url", [
    ("www.example.com/a.pdf", "http://www.example.com/a.pdf"),
    ("https://example.com/a.pdf", "https://example.com/a.pdf"),
    ("http_manual.pdf", None),  # a file name, not a web address
])
def test_web_address_of_file_is_loaded(pane, pack, monkeypatch, value, url) -> None:  # noqa: F811
    from basyx.aas import model

    o = objectsOf(pack)
    file = model.File("Manual", "application/pdf", value=value)
    o["submodel"].submodel_element.add(file)
    loaded = []
    monkeypatch.setattr(pane.mediaWidget, "load", lambda u: loaded.append(u.toString()))
    pane.openItem(indexOf(pane, (pack, o["submodel"], file)))
    assert loaded == ([url] if url else [])
