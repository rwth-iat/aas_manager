import pytest

from aas_editor_test.test_deep_search import objectsOf, pack  # noqa: F401  fixture


def emptyValueListSpec():
    """A data specification basyx accepts but the schema does not: no values."""
    from basyx.aas import model

    content = model.DataSpecificationIEC61360(
        preferred_name=model.PreferredNameTypeIEC61360({"en": "x"}), value_list=set())
    templates = "https://admin-shell.io/DataSpecificationTemplates"
    ref = model.ExternalReference((model.Key(
        model.KeyTypes.GLOBAL_REFERENCE,
        f"{templates}/DataSpecificationIEC61360/3/0"),))
    return model.EmbeddedDataSpecification(ref, content)


def jsonOf(obj) -> dict:
    import json

    from basyx.aas.adapter.json import AASToJsonEncoder

    return json.loads(json.dumps(obj, cls=AASToJsonEncoder))


class TestObjectsAlong:
    def test_nested_element_by_id_short(self, pack) -> None:  # noqa: F811
        from aas_editor.models.validation import objectsAlong

        o = objectsOf(pack)
        data = jsonOf(o["submodel"])
        names = [e["idShort"] for e in data["submodelElements"]]
        info, email = names.index("Info"), names.index("Email")
        path = ("submodelElements", info, "value", 0, "idShort")
        assert objectsAlong(o["submodel"], data, path) == \
            ((o["submodel"], o["info"], o["phone"]), ("idShort",))
        assert objectsAlong(o["submodel"], data, ("submodelElements", email)) == \
            ((o["submodel"], o["email"]), ())
        assert objectsAlong(o["submodel"], data, ("idShort",)) == \
            ((o["submodel"],), ("idShort",))

    def test_set_children_by_id_short_not_by_set_order(self, qapp) -> None:
        """The JSON writer may sort a set: its place there is not the set's."""
        from basyx.aas import model

        from aas_editor.models.validation import objectsAlong

        b, a = (model.Property(n, model.datatypes.String) for n in "ba")
        submodel = model.Submodel("urn:sm", submodel_element=[b, a])
        data = {"submodelElements": [{"idShort": "a"}, {"idShort": "b"}]}
        assert objectsAlong(submodel, data, ("submodelElements", 0, "value")) == \
            ((submodel, a), ("value",))

    def test_operation_variables_unwrapped(self, qapp) -> None:
        from basyx.aas import model

        from aas_editor.models.validation import objectsAlong

        variable = model.Property("in", model.datatypes.String)
        operation = model.Operation("op", input_variable=[variable])
        submodel = model.Submodel("urn:sm", submodel_element=[operation])
        path = ("submodelElements", 0, "inputVariables", 0, "value", "valueType")
        assert objectsAlong(submodel, jsonOf(submodel), path) == \
            ((submodel, operation, variable), ("valueType",))

    def test_list_items_without_id_short_by_index(self, qapp) -> None:
        from basyx.aas import model

        from aas_editor.models.validation import objectsAlong

        items = [model.Property(None, model.datatypes.String, value=v) for v in "ab"]
        values = model.SubmodelElementList(
            "Values", model.Property, value_type_list_element=model.datatypes.String,
            value=items)
        submodel = model.Submodel("urn:sm", submodel_element=[values])
        path = ("submodelElements", 0, "value", 1, "value")
        assert objectsAlong(submodel, jsonOf(submodel), path) == \
            ((submodel, values, items[1]), ("value",))


class TestValidate:
    def test_valid_files_have_no_problems(self, pack) -> None:  # noqa: F811
        from aas_editor.models.validation import validate

        assert validate([pack]) == []

    def test_problems_belong_to_their_objects(self, pack) -> None:  # noqa: F811
        from basyx.aas import model

        from aas_editor.models.validation import validate

        o = objectsOf(pack)
        o["cd"].embedded_data_specifications.append(emptyValueListSpec())
        o["phone"].embedded_data_specifications.append(emptyValueListSpec())
        result = validate([pack])
        assert [found.objects for found in result] == \
            [(pack, o["submodel"], o["info"], o["phone"]), (pack, o["cd"])]
        [(field, message)] = result[0].problems
        assert field[0] == "embeddedDataSpecifications"
        assert "must not be empty" in message
        assert isinstance(o["cd"], model.ConceptDescription)

    def test_cancel_stops(self, pack) -> None:  # noqa: F811
        from aas_editor.models.validation import validate

        objectsOf(pack)["cd"].embedded_data_specifications.append(emptyValueListSpec())
        assert validate([pack], cancelled=lambda: True) == []


def test_messages_name_the_field_inside_the_object(pack) -> None:  # noqa: F811
    from aas_editor.models.validation import validate

    objectsOf(pack)["phone"].embedded_data_specifications.append(emptyValueListSpec())
    [found] = validate([pack])
    [(field, message)] = found.problems
    assert message.startswith(
        "embeddedDataSpecifications[0] › dataSpecificationContent")
    assert "submodelElements" not in message


@pytest.fixture
def panel(qapp, pack):  # noqa: F811
    from aas_editor.widgets.problems_panel import ProblemsPanel

    panel = ProblemsPanel(packs=lambda: [pack])
    panel.show()
    return panel


def runCheck(qapp, panel) -> None:
    from aas_editor_test.test_open_async import waitUntil

    done = []
    panel.checkFinished.connect(lambda: done.append(True))
    panel.check()
    assert waitUntil(qapp, lambda: done, timeout=10)


class TestProblemsPanel:
    def test_no_problems(self, qapp, panel) -> None:
        runCheck(qapp, panel)
        assert panel.summaryLabel.text() == "No problems"

    def test_problems_grouped_by_file_and_object(
            self, qapp, panel, pack) -> None:  # noqa: F811
        from PyQt6.QtCore import QModelIndex

        o = objectsOf(pack)
        o["cd"].embedded_data_specifications.append(emptyValueListSpec())
        o["phone"].embedded_data_specifications.append(emptyValueListSpec())
        runCheck(qapp, panel)
        assert panel.summaryLabel.text() == "2 problems in 2 objects"
        model = panel.resultsView.model()
        fileRow = model.index(0, 0)
        assert pack.name in fileRow.data()
        objects = [model.index(r, 0, fileRow).data()
                   for r in range(model.rowCount(fileRow))]
        assert objects == ["Contact › Info › Phone", "PhoneConcept"]
        problem = model.index(0, 0, model.index(0, 0, fileRow))
        assert "must not be empty" in problem.data()

    def test_click_and_double_click_report_object_and_field(
            self, qapp, panel, pack) -> None:  # noqa: F811
        o = objectsOf(pack)
        o["phone"].embedded_data_specifications.append(emptyValueListSpec())
        runCheck(qapp, panel)
        selected, activated = [], []
        panel.resultSelected.connect(lambda objects, field: selected.append(objects))
        panel.resultActivated.connect(lambda objects, field: activated.append(field))
        model = panel.resultsView.model()
        problem = model.index(0, 0, model.index(0, 0, model.index(0, 0)))
        panel.resultsView.clicked.emit(problem)
        panel.resultsView.doubleClicked.emit(problem)
        assert selected[0][-1] is o["phone"]
        assert activated[0][0] == "embeddedDataSpecifications"

    def test_changes_offer_check_again(self, qapp, panel) -> None:
        runCheck(qapp, panel)
        panel.markOutdated()
        assert not panel.outdatedBtn.isHidden()


class TestUnreadableFileInPanel:
    def fileCheck(self, tmp_path):
        from aas_editor.utils.file_check import FileCheck, FileProblem

        return FileCheck(tmp_path / "broken.json", [
            FileProblem(9, "assetAdministrationShells[0]", "'x' is required"),
            FileProblem(12, "submodels[0] › idShort", "must not be empty")])

    def fileRows(self, panel):
        model = panel.resultsView.model()
        top = model.index(0, 0)
        rows = [model.index(r, 0, top).data() for r in range(model.rowCount(top))]
        return top.data(), rows

    def test_listed_on_top_with_reader_error(self, qapp, panel, tmp_path) -> None:
        panel.showFileCheck(self.fileCheck(tmp_path), "ValueError: bad file")
        title, rows = self.fileRows(panel)
        assert title == "broken.json: 2 problems against the AAS 3.1 schema " \
                        "(normal opening failed)"
        assert rows == ["Reader: ValueError: bad file",
                        "Line 9: assetAdministrationShells[0]: 'x' is required",
                        "Line 12: submodels[0] › idShort: must not be empty"]

    def test_stays_after_a_check_and_can_be_removed(
            self, qapp, panel, tmp_path) -> None:
        panel.showFileCheck(self.fileCheck(tmp_path), "ValueError: bad file")
        runCheck(qapp, panel)
        assert self.fileRows(panel)[0].startswith("broken.json: 2 problems")
        panel.removeFileCheck(tmp_path / "broken.json")
        assert panel.resultsView.model().rowCount() == 0

    def test_copy_puts_the_list_on_the_clipboard(self, qapp, panel, tmp_path) -> None:
        from PyQt6.QtWidgets import QApplication

        panel.showFileCheck(self.fileCheck(tmp_path), "ValueError: bad file")
        panel.copyFileCheck(tmp_path / "broken.json")
        copied = QApplication.clipboard().text()
        assert copied.startswith(str(tmp_path / "broken.json"))
        assert "Line 12: submodels[0] › idShort: must not be empty" in copied


class TestDroppedInPanel:
    def test_tolerant_open_listed_and_removed_after_save(
            self, qapp, panel, tmp_path) -> None:
        from aas_editor.package import DroppedObject

        class FakePack:
            file = tmp_path / "broken.json"
            dropped = [DroppedObject("SubmodelElementCollection", "Contact", None,
                                     "bad"),
                       DroppedObject("submodelElementList", None, 634, "no type")]

        panel.showDropped(FakePack())
        model = panel.resultsView.model()
        top = model.index(0, 0)
        assert top.data() == "broken.json: opened in tolerant mode, 2 objects dropped"
        assert [model.index(r, 0, top).data() for r in range(model.rowCount(top))] == \
            ["SubmodelElementCollection 'Contact': bad",
             "Line 634: submodelElementList: no type"]
        panel.removeFileCheck(FakePack.file)
        assert model.rowCount() == 0


def test_no_check_again_offer_before_a_check(qapp, panel) -> None:
    panel.markOutdated()
    assert panel.outdatedBtn.isHidden()


def test_edit_during_the_first_check_offers_check_again(qapp, panel) -> None:
    from aas_editor_test.test_open_async import waitUntil

    done = []
    panel.checkFinished.connect(lambda: done.append(True))
    panel.check()
    panel.markOutdated()
    assert waitUntil(qapp, lambda: done, timeout=10)
    assert not panel.outdatedBtn.isHidden()


def test_dropped_entry_comes_before_schema_problems(qapp, panel, tmp_path) -> None:
    from aas_editor.package import DroppedObject
    from aas_editor.utils.file_check import FileCheck

    class FakePack:
        file = tmp_path / "broken.json"
        dropped = [DroppedObject("Property", "P", None, "bad")]

    panel.showFileCheck(FileCheck(FakePack.file), "ValueError")
    panel.showDropped(FakePack())
    assert "dropped" in panel.resultsView.model().index(0, 0).data()


class TestCountAndStaleEntries:
    def check(self, file, count: int):
        from aas_editor.utils.file_check import FileCheck, FileProblem

        return FileCheck(file, [FileProblem(i, "x", "bad") for i in range(count)])

    def test_count_follows_entries(self, qapp, panel, tmp_path) -> None:
        counts = []
        panel.countChanged.connect(counts.append)
        panel.showFileCheck(self.check(tmp_path / "a.json", 3), "error")
        panel.showFileCheck(self.check(tmp_path / "b.json", 2), "error")
        panel.removeFileCheck(tmp_path / "a.json")
        assert counts == [3, 5, 2]
        assert panel.count() == 2

    def test_new_open_clears_entries_of_files_not_open(
            self, qapp, panel, tmp_path) -> None:
        from aas_editor.package import DroppedObject

        class OpenPack:
            file = tmp_path / "open.json"
            dropped = [DroppedObject("Property", "P", None, "bad")]

        panel.showFileCheck(self.check(tmp_path / "failed.json", 3), "error")
        panel.showDropped(OpenPack())
        panel.removeUnopened(openFiles={OpenPack.file})
        model = panel.resultsView.model()
        assert model.rowCount() == 1
        assert "open.json" in model.index(0, 0).data()


def test_tooltip_shows_markup_in_values_as_text(
        qapp, panel, pack, monkeypatch) -> None:  # noqa: F811
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextDocument

    from aas_editor.models.validation import ObjectProblems
    from aas_editor.widgets import problems_panel

    message = "category: '<img src=x>A</b>' must not be so"
    monkeypatch.setattr(problems_panel, "validate", lambda *a, **k: [
        ObjectProblems((pack, objectsOf(pack)["phone"]), [(("category",), message)])])
    runCheck(qapp, panel)
    model = panel.resultsView.model()
    problem = model.index(0, 0, model.index(0, 0, model.index(0, 0)))
    shown = QTextDocument()
    shown.setHtml(problem.data(Qt.ItemDataRole.ToolTipRole))
    assert shown.toPlainText().replace("\xa0", " ") == message


def test_unexpected_check_error_is_shown(qapp, panel, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise TypeError("odd object")
    monkeypatch.setattr("aas_editor.widgets.problems_panel.validate", broken)
    runCheck(qapp, panel)  # finishes instead of staying on "Checking…"
    assert "odd object" in panel.summaryLabel.text()
