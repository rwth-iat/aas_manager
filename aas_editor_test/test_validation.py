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


class TestObjectsAlong:
    def test_nested_element_by_id_short(self, pack) -> None:  # noqa: F811
        from aas_editor.models.validation import objectsAlong

        o = objectsOf(pack)
        path = ("submodelElements", 0, "value", 0, "idShort")
        assert objectsAlong(o["submodel"], path) == \
            ((o["submodel"], o["info"], o["phone"]), ("idShort",))
        assert objectsAlong(o["submodel"], ("submodelElements", 1)) == \
            ((o["submodel"], o["email"]), ())
        assert objectsAlong(o["submodel"], ("idShort",)) == \
            ((o["submodel"],), ("idShort",))

    def test_list_items_without_id_short_by_index(self, qapp) -> None:
        from basyx.aas import model

        from aas_editor.models.validation import objectsAlong

        items = [model.Property(None, model.datatypes.String, value=v) for v in "ab"]
        values = model.SubmodelElementList(
            "Values", model.Property, value_type_list_element=model.datatypes.String,
            value=items)
        submodel = model.Submodel("urn:sm", submodel_element=[values])
        path = ("submodelElements", 0, "value", 1, "value")
        assert objectsAlong(submodel, path) == \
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
