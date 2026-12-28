# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import io
from pathlib import Path

import pytest
from basyx.aas.adapter.aasx import DictSupplementaryFileContainer
from basyx.aas.model import AssetAdministrationShell, AssetInformation, AssetKind, ConceptDescription, \
    File, ModelReference, Submodel

from aas_editor.package import Package, StoredFile


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

class TestPackageLoad:
    def test_load_aasx(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        assert pkg.file == aasx_file.absolute()

    def test_load_json(self, qapp: object, json_file: Path) -> None:
        pkg = Package(json_file)
        assert pkg.file == json_file.absolute()

    def test_ids_offered_as_completions_once(self, qapp: object, json_file: Path) -> None:
        from basyx.aas.model import Key

        from aas_editor.settings.defaults import DEFAULT_COMPLETIONS

        ids = DEFAULT_COMPLETIONS[Key]["value"]
        pkg = Package(json_file)
        Package(json_file)
        assert all(ids.count(obj.id) == 1 for obj in pkg.objStore)

    @pytest.mark.parametrize("suffix", ["json", "xml", "aasx"])
    def test_objects_keep_the_order_of_the_file(self, qapp: object, tmp_path: Path,
                                                suffix: str) -> None:
        import copy

        pkg = Package()
        ids = [f"urn:cd{i:03}" for i in range(200)]
        for id_ in ids:
            pkg.add(ConceptDescription(id_))
        file = tmp_path / f"many.{suffix}"
        pkg.write(file)
        pkg = Package(file)
        assert [obj.id for obj in pkg.concept_descriptions] == ids
        copied = copy.deepcopy(pkg)
        assert [obj.id for obj in copied.concept_descriptions] == ids
        first = next(iter(copied.objStore))
        copied.discard(first)
        copied.discard(first)
        assert [obj.id for obj in copied.concept_descriptions] == ids[1:]

    def test_empty_package(self, qapp: object) -> None:
        pkg = Package()
        assert pkg.numOfShells == 0
        assert pkg.numOfSubmodels == 0
        assert pkg.numOfConceptDescriptions == 0

    def test_wrong_extension_raises(self, qapp: object, tmp_path: Path) -> None:
        dummy = tmp_path / "file.txt"
        dummy.write_text("not an aas file")
        with pytest.raises(TypeError):
            Package(dummy)

    def test_nonexistent_file_raises(self, qapp: object, tmp_path: Path) -> None:
        with pytest.raises(Exception):
            Package(tmp_path / "does_not_exist.aasx")


# ---------------------------------------------------------------------------
# Object-store access
# ---------------------------------------------------------------------------

class TestPackageContent:
    def test_shells_are_aas_type(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        for shell in pkg.shells:
            assert isinstance(shell, AssetAdministrationShell)

    def test_submodels_are_submodel_type(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        for submodel in pkg.submodels:
            assert isinstance(submodel, Submodel)

    def test_concept_descriptions_type(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        for cd in pkg.concept_descriptions:
            assert isinstance(cd, ConceptDescription)

    def test_count_properties_match_iteration(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        assert pkg.numOfShells == len(list(pkg.shells))
        assert pkg.numOfSubmodels == len(list(pkg.submodels))
        assert pkg.numOfConceptDescriptions == len(list(pkg.concept_descriptions))

    def test_name_matches_filename(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        assert pkg.name == aasx_file.name


# ---------------------------------------------------------------------------
# Modify (add / discard)
# ---------------------------------------------------------------------------

class TestPackageModify:
    def test_add_submodel(self, qapp: object) -> None:
        pkg = Package()
        submodel = Submodel(id_="https://example.com/test-submodel")
        pkg.add(submodel)
        assert pkg.numOfSubmodels == 1

    def test_discard_submodel(self, qapp: object, aasx_file: Path) -> None:
        pkg = Package(aasx_file)
        initial_count = pkg.numOfSubmodels
        submodels = list(pkg.submodels)
        if not submodels:
            pytest.skip("TestPackage.aasx contains no submodels")
        pkg.discard(submodels[0])
        assert pkg.numOfSubmodels == initial_count - 1


# ---------------------------------------------------------------------------
# Write round-trips
# ---------------------------------------------------------------------------

class TestPackageWrite:
    def _roundtrip(self, qapp: object, aasx_file: Path, tmp_path: Path, ext: str) -> None:
        src = Package(aasx_file)
        shells_count = src.numOfShells
        submodels_count = src.numOfSubmodels
        cds_count = src.numOfConceptDescriptions

        out_file = tmp_path / f"out.{ext}"
        src.write(out_file)

        reloaded = Package(out_file)
        assert reloaded.numOfShells == shells_count
        assert reloaded.numOfSubmodels == submodels_count
        assert reloaded.numOfConceptDescriptions == cds_count

    def test_write_json_roundtrip(self, qapp: object, aasx_file: Path, tmp_path: Path) -> None:
        self._roundtrip(qapp, aasx_file, tmp_path, "json")

    def test_write_xml_roundtrip(self, qapp: object, aasx_file: Path, tmp_path: Path) -> None:
        self._roundtrip(qapp, aasx_file, tmp_path, "xml")

    def test_write_aasx_roundtrip(self, qapp: object, aasx_file: Path, tmp_path: Path) -> None:
        self._roundtrip(qapp, aasx_file, tmp_path, "aasx")

    def test_write_wrong_extension_raises(self, qapp: object, aasx_file: Path, tmp_path: Path) -> None:
        pkg = Package(aasx_file)
        with pytest.raises(TypeError):
            pkg.write(tmp_path / "out.txt")

    def test_failed_write_keeps_old_file(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        out_file = tmp_path / "out.xml"
        pkg = Package()
        pkg.add(Submodel("urn:sm1"))
        pkg.write(out_file)
        before = out_file.read_bytes()

        def failingWriter(*args, **kwargs):
            raise ValueError("serializer failed")
        monkeypatch.setattr("aas_editor.package.write_aas_xml_file", failingWriter)

        with pytest.raises(ValueError):
            Package(out_file).write()
        assert out_file.read_bytes() == before
        assert not out_file.with_name("out.xml.tmp").exists()

    def test_aasx_with_missing_embedded_file_is_refused(self, qapp: object,
                                                         tmp_path: Path) -> None:
        from basyx.aas.model import File

        pkg = Package()
        pkg.add(Submodel("urn:sm1", submodel_element=[
            File("doc", "application/pdf", value="/aasx/files/missing.pdf"),
            File("web", "text/html", value="https://example.com/x.html")]))
        with pytest.raises(ValueError, match="/aasx/files/missing.pdf"):
            pkg.write(tmp_path / "out.aasx")
        assert not (tmp_path / "out.aasx").exists()

    def test_failed_save_as_keeps_path(self, qapp: object, tmp_path: Path) -> None:
        pkg = Package()
        pkg.add(Submodel("urn:sm1"))
        pkg.write(tmp_path / "a.json")
        with pytest.raises(OSError):
            pkg.write(tmp_path / "no_dir" / "b.json")
        assert pkg.file == tmp_path / "a.json"

    def test_read_only_file_is_not_overwritten(
        self, qapp: object, tmp_path: Path
    ) -> None:
        out = tmp_path / "a.json"
        pkg = Package()
        pkg.add(Submodel("urn:sm1"))
        pkg.write(out)
        before = out.read_bytes()
        out.chmod(0o444)
        pkg.add(Submodel("urn:sm2"))
        try:
            with pytest.raises(PermissionError):
                pkg.write()
            assert out.read_bytes() == before
        finally:
            out.chmod(0o644)

    def test_save_keeps_mode_and_symlink(self, qapp: object, tmp_path: Path) -> None:
        real = tmp_path / "real.json"
        pkg = Package()
        pkg.add(Submodel("urn:sm1"))
        pkg.write(real)
        real.chmod(0o640)
        link = tmp_path / "link.json"
        link.symlink_to(real)
        linked = Package(link)
        linked.add(Submodel("urn:sm2"))
        linked.write()
        assert link.is_symlink()
        assert Package(real).numOfSubmodels == 2
        assert real.stat().st_mode & 0o777 == 0o640

    def test_aasx_keeps_metadata_and_thumbnail(
        self, qapp: object, tmp_path: Path
    ) -> None:
        import pyecma376_2
        from basyx.aas.adapter.aasx import AASXReader, AASXWriter

        src = tmp_path / "src.aasx"
        with AASXWriter(src.as_posix()) as writer:
            writer.write_all_aas_objects("/aasx/data.json", Package().objStore,
                                         DictSupplementaryFileContainer(), True)
            props = pyecma376_2.OPCCoreProperties()
            props.creator = "Alice"
            writer.write_core_properties(props)
            writer.write_thumbnail("/thumb.png", b"\x89PNG", "image/png")
        pkg = Package(src)
        pkg.add(Submodel("urn:sm1"))
        pkg.write()
        with AASXReader(src.as_posix()) as reader:
            assert reader.get_core_properties().creator == "Alice"
            assert reader.get_core_properties().modified is not None
            assert reader.get_thumbnail() == b"\x89PNG"

    def test_aasx_with_odd_metadata_still_opens(
        self, qapp: object, tmp_path: Path
    ) -> None:
        import re
        import zipfile

        import pyecma376_2
        from basyx.aas.adapter.aasx import AASXWriter

        src = tmp_path / "src.aasx"
        with AASXWriter(src.as_posix()) as writer:
            writer.write_all_aas_objects("/aasx/data.json", Package().objStore,
                                         DictSupplementaryFileContainer(), True)
            props = pyecma376_2.OPCCoreProperties()
            props.created = __import__("datetime").datetime(2020, 5, 1)
            writer.write_core_properties(props)
        odd = tmp_path / "odd.aasx"
        with zipfile.ZipFile(src) as old, zipfile.ZipFile(odd, "w") as new:
            for info in old.infolist():
                data = old.read(info)
                if info.filename == "docProps/core.xml":  # year only: valid W3CDTF
                    data = re.sub(rb"(created[^>]*>)[^<]*", rb"\g<1>2020", data)
                new.writestr(info, data)
        pkg = Package(odd)
        pkg.write()  # and saves
        assert Package(odd).coreProperties is not None

    def test_shared_thumbnail_is_written_once(
        self, qapp: object, tmp_path: Path
    ) -> None:
        import io
        import zipfile

        from basyx.aas.adapter.aasx import AASXReader
        from basyx.aas.model import Resource

        pkg = Package()
        shell = self._shell("urn:aas1")
        shell.asset_information.default_thumbnail = Resource(
            "/aasx/thumb.png", "image/png"
        )
        pkg.add(shell)
        name = pkg.fileStore.add_file(
            "/aasx/thumb.png", io.BytesIO(b"\x89PNG"), "image/png"
        )
        pkg.thumbnail = (name, b"\x89PNG", "image/png")
        out = tmp_path / "out.aasx"
        pkg.write(out)
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
        assert len(names) == len(set(names))
        with AASXReader(out.as_posix()) as reader:
            assert reader.get_thumbnail() == b"\x89PNG"

    def test_file_with_odd_name_can_be_saved(
        self, qapp: object, tmp_path: Path
    ) -> None:
        for name in ("Prüf ü.pdf", "a#b[1].pdf", "dot."):
            local = tmp_path / name
            local.write_bytes(name.encode())
            pkg, stored = Package(), StoredFile(filePath=str(local))
            pkg.add(stored)
            pkg.add(self._submodelWithFiles(stored.name))
            out = tmp_path / "out.aasx"
            pkg.write(out)
            reopened = Package(out)
            [element] = next(iter(reopened.submodels)).submodel_element
            assert StoredFile(element.value, reopened.fileStore).value == name.encode()

    def test_aasx_with_umlaut_part_can_be_saved(
        self, qapp: object, tmp_path: Path
    ) -> None:
        import zipfile

        pkg = Package()
        pkg.fileStore.add_file("/pruef.pdf", io.BytesIO(b"%PDF"), "application/pdf")
        pkg.add(self._submodelWithFiles("/pruef.pdf"))
        pkg.write(tmp_path / "ascii.aasx")
        src = tmp_path / "umlaut.aasx"  # as other tools write it
        with zipfile.ZipFile(tmp_path / "ascii.aasx") as old, \
                zipfile.ZipFile(src, "w") as new:
            for info in old.infolist():
                new.writestr(info.filename.replace("pruef", "prüf"),
                             old.read(info).replace(b"pruef", "prüf".encode()))
        pkg = Package(src)
        pkg.write()
        reopened = Package(src)
        [element] = next(iter(reopened.submodels)).submodel_element
        assert StoredFile(element.value, reopened.fileStore).value == b"%PDF"

    def test_names_differing_in_case_keep_their_contents(
        self, qapp: object, tmp_path: Path
    ) -> None:
        # Part names are case-insensitive: the second would replace the first
        pkg = Package()
        names = [pkg.fileStore.add_file(name, io.BytesIO(name.encode()), "text/plain")
                 for name in ("/A.txt", "/a.txt")]
        pkg.add(self._submodelWithFiles(*names))
        out = tmp_path / "out.aasx"
        pkg.write(out)
        reopened = Package(out)
        assert {element.id_short: StoredFile(element.value, reopened.fileStore).value
                for element in next(iter(reopened.submodels)).submodel_element} \
            == {"File0": b"/A.txt", "File1": b"/a.txt"}

    def test_unreferenced_files_are_kept(self, qapp: object, tmp_path: Path) -> None:
        # Added under Files, or only related in a package of another tool
        import zipfile

        pkg = Package()
        pkg.add(self._submodelWithFiles("/used.txt"))
        for name in ("/used.txt", "/My manual.txt"):
            pkg.fileStore.add_file(name, io.BytesIO(name.encode()), "text/plain")
        pkg.thumbnail = ("/my%20manual.txt", b"old", "text/plain")
        out = tmp_path / "out.aasx"
        pkg.write(out)
        for _ in range(2):
            pkg = Package(out)
            for name in ("/used.txt", "/My manual.txt"):
                stored = pkg.fileStore.nameOfPart(name)
                assert StoredFile(stored, pkg.fileStore).value == name.encode()
            assert len(pkg.fileStore) == 2
            with zipfile.ZipFile(out) as package:
                parts = [name.lower() for name in package.namelist()]
            assert len(parts) == len(set(parts))
            pkg.write()

    @staticmethod
    def _submodelWithFiles(*names: str) -> Submodel:
        return Submodel("urn:files", submodel_element=[
            File(f"File{i}", content_type="application/pdf", value=name)
            for i, name in enumerate(names)])

    @staticmethod
    def _shell(id_: str) -> AssetAdministrationShell:
        return AssetAdministrationShell(AssetInformation(AssetKind.INSTANCE, global_asset_id=f"{id_}:asset"),
                                        id_=id_)

    def test_submodel_refs_unchanged_with_two_shells(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(Package, "allSubmodelRefsToAas", property(lambda self: True))
        shell1, shell2 = self._shell("urn:aas1"), self._shell("urn:aas2")
        sm1, sm2 = Submodel("urn:sm1"), Submodel("urn:sm2")
        shell1.submodel = {ModelReference.from_referable(sm1)}
        shell2.submodel = {ModelReference.from_referable(sm2)}
        pkg = Package()
        for obj in (shell1, shell2, sm1, sm2):
            pkg.add(obj)

        pkg.write(tmp_path / "out.json")

        assert {ref.key[0].value for ref in shell1.submodel} == {"urn:sm1"}
        assert {ref.key[0].value for ref in shell2.submodel} == {"urn:sm2"}

    def test_submodel_refs_added_with_one_shell(self, qapp: object, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(Package, "allSubmodelRefsToAas", property(lambda self: True))
        shell = self._shell("urn:aas1")
        pkg = Package()
        pkg.add(shell)
        pkg.add(Submodel("urn:sm1"))

        pkg.write(tmp_path / "out.json")

        assert {ref.key[0].value for ref in shell.submodel} == {"urn:sm1"}


# ---------------------------------------------------------------------------
# StoredFile
# ---------------------------------------------------------------------------

class TestStoredFile:
    def test_not_saved_in_store_by_default(self, tmp_path: Path) -> None:
        dummy = tmp_path / "image.png"
        dummy.write_bytes(b"\x89PNG")
        sf = StoredFile(filePath=str(dummy))
        assert sf.savedInStore() is False

    def test_saved_in_store_with_filestore(self) -> None:
        store = DictSupplementaryFileContainer()
        store.add_file("/image.png", file=io.BytesIO(b"\x89PNG"), content_type="image/png")
        sf = StoredFile(name="/image.png", fileStore=store)
        assert sf.savedInStore() is True

    def test_mime_type_guessing_png(self, tmp_path: Path) -> None:
        dummy = tmp_path / "image.png"
        dummy.write_bytes(b"\x89PNG")
        sf = StoredFile(filePath=str(dummy))
        assert sf.mime_type == "image/png"

    def test_mime_type_unknown_fallback(self, tmp_path: Path) -> None:
        dummy = tmp_path / "file.unknownextension123"
        dummy.write_bytes(b"binary")
        sf = StoredFile(filePath=str(dummy))
        assert sf.mime_type == "application/octet-stream"

    def test_name_setter_rejects_empty_string(self, tmp_path: Path) -> None:
        dummy = tmp_path / "image.png"
        dummy.write_bytes(b"\x89PNG")
        sf = StoredFile(filePath=str(dummy))
        with pytest.raises(TypeError):
            sf.name = ""

    def test_name_setter_leaves_local_file_alone(self, tmp_path: Path) -> None:
        dummy = tmp_path / "image.png"
        dummy.write_bytes(b"\x89PNG")
        sf = StoredFile(filePath=str(dummy))
        with pytest.raises(ValueError):
            sf.name = "renamed.png"
        assert dummy.exists() and not (tmp_path / "renamed.png").exists()

    def test_rename_gives_a_name_that_can_be_saved(self) -> None:
        pkg = Package()
        name = pkg.fileStore.add_file("/a.pdf", io.BytesIO(b"%PDF"), "application/pdf")
        stored = StoredFile(name, pkg.fileStore)
        stored.name = "docs/Prüf.pdf"
        assert stored.name == "/docs/Pr%C3%BCf.pdf" and stored.value == b"%PDF"
        stored.name = "/docs/pr%C3%BCf.pdf"  # its own name in other case
        assert stored.name == "/docs/pr%C3%BCf.pdf"
        with pytest.raises(TypeError):
            stored.name = "/"
        assert stored.value == b"%PDF"

    def test_same_content_stays_two_files(self) -> None:
        """Merged, deleting or renaming one of them back would take the other."""
        pkg = Package()
        for name in ("/a.pdf", "/b.pdf"):
            pkg.fileStore.add_file(name, io.BytesIO(b"%PDF"), "application/pdf")
        first, second = (StoredFile(name, pkg.fileStore) for name in ("/a.pdf", "/b.pdf"))
        second.name = "/A.pdf"
        assert second.name != first.name and len(pkg.fileStore) == 2
        second.name = second.name  # its own name is free
        first.name = "/A.PDF"
        assert first.name == "/A.PDF" and len(pkg.fileStore) == 2
        copy = StoredFile("/A.PDF", pkg.fileStore)
        pkg.add(copy)
        assert copy.name != first.name and len(pkg.fileStore) == 3

    def test_setfilestore_rejects_wrong_type(self) -> None:
        with pytest.raises(TypeError):
            StoredFile(name="test", fileStore="not-a-filestore")


def test_package_in_tree_can_be_copied(qapp: object, aasx_file: Path) -> None:
    import copy

    from aas_editor_test.test_performance import newPackTreeView

    pkg = Package(aasx_file)
    newPackTreeView().add_pack_to_tree(pkg)  # hooks the model to the package
    copied = copy.deepcopy(pkg)
    assert copied.onChanged is None and pkg.onChanged is not None


def test_rename_reaches_the_other_rows_of_the_file(qapp: object) -> None:
    """Rebuilt rows have their own object: an undone rename is of the old one."""
    pack = Package()
    pack.fileStore.add_file("/a.txt", io.BytesIO(b"a"), "text/plain")
    old, shown = (StoredFile("/a.txt", pack.fileStore) for _ in range(2))
    deleted = StoredFile("/a.txt", pack.fileStore)
    kept = DictSupplementaryFileContainer()
    deleted.setFileStore(kept.add_file("/a.txt", io.BytesIO(b"d"), "text/plain"), kept)
    old.name = "/b.txt"
    assert deleted.value == b"d"
    assert shown.name == "/b.txt" and shown.value == b"a"
