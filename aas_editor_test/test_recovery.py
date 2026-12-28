# QtWebEngineWidgets must be imported before the QApplication exists (qapp)
from PyQt6 import QtWebEngineWidgets  # noqa: F401
import json
import logging
from pathlib import Path

import pytest

from aas_editor import package as package_mod
from aas_editor.package import Package
from aas_editor.utils.recovery import (
    find_recovery_files,
    delete_recovery_file,
    cleanup_recovery_dir,
)


def _write_entry(recovery_dir: Path, name: str, original_path, data: str = "{}"):
    """Write a recovery data file and its sidecar meta, as write_recovery would."""
    recovery_dir.mkdir(parents=True, exist_ok=True)
    rec = recovery_dir / f"{name}.json"
    rec.write_text(data)
    meta = recovery_dir / f"{name}.meta.json"
    meta.write_text(json.dumps({
        "original_path": Path(original_path).as_posix(),
        "recovery_filename": rec.name,
    }))
    return rec, meta


# ---------------------------------------------------------------------------
# Package.write_recovery / delete_recovery
# ---------------------------------------------------------------------------

class TestWriteRecovery:
    def test_writes_json_data_and_meta(self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        pkg = Package(json_file)
        rec = pkg.write_recovery(tmp_path)
        meta = tmp_path / f"{rec.stem}.meta.json"
        assert rec.suffix == ".json"
        assert rec.exists()
        assert json.loads(meta.read_text())["original_path"] == json_file.absolute().as_posix()

    def test_aasx_recovery_is_json_only(self, qapp: object, aasx_file: Path, tmp_path: Path) -> None:
        pkg = Package(aasx_file)
        rec = pkg.write_recovery(tmp_path)
        assert rec.suffix == ".json"
        assert not list(tmp_path.glob("*.aasx"))

    def test_recovery_roundtrips(self, qapp: object, aasx_file: Path, tmp_path: Path) -> None:
        src = Package(aasx_file)
        rec = src.write_recovery(tmp_path)
        reloaded = Package(rec)
        assert reloaded.numOfShells == src.numOfShells
        assert reloaded.numOfSubmodels == src.numOfSubmodels

    def test_original_path_unchanged_after_write(self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        pkg = Package(json_file)
        pkg.write_recovery(tmp_path)
        assert pkg.file == json_file.absolute()

    def test_failed_write_leaves_no_tmp_or_meta(self, qapp: object, json_file: Path, tmp_path: Path, monkeypatch) -> None:
        pkg = Package(json_file)

        def boom(fileIO, store, **kwargs):
            fileIO.write("partial")  # a real, half-written temp file
            raise RuntimeError("write failed")

        monkeypatch.setattr(package_mod, "write_aas_json_file", boom)
        with pytest.raises(RuntimeError):
            pkg.write_recovery(tmp_path)
        assert not list(tmp_path.glob("*.tmp*"))
        assert not list(tmp_path.glob("*.meta.json"))

    def test_delete_recovery_removes_all(self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        pkg = Package(json_file)
        rec = pkg.write_recovery(tmp_path)
        pkg.delete_recovery()
        assert not rec.exists()
        assert not (tmp_path / f"{rec.stem}.meta.json").exists()

    def test_delete_recovery_for_previous_file(self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        pkg = Package(json_file)
        rec = pkg.write_recovery(tmp_path)
        pkg.file = tmp_path / "saved_as.json"  # Save-As moved the current path
        pkg.delete_recovery()
        assert not rec.exists()

    def test_instances_on_one_file_keep_own_recovery(
            self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        crashed, running = Package(json_file), Package(json_file)
        crashedRec = crashed.write_recovery(tmp_path, writer="crashed")
        running.write_recovery(tmp_path, writer="running")
        running.delete_recovery()  # saved or discarded by the running one
        assert crashedRec.exists()
        assert find_recovery_files(tmp_path, skipWriters={"running"}) == {
            json_file.resolve(): crashedRec}

    def test_restored_recovery_is_deleted_on_save(
            self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        rec = Package(json_file).write_recovery(tmp_path, writer="crashed")
        restored = Package.restore_from_recovery(rec, json_file)
        restored.write_recovery(tmp_path, writer="next")
        restored.delete_recovery()
        assert not list(tmp_path.iterdir())


# ---------------------------------------------------------------------------
# Package.restore_from_recovery
# ---------------------------------------------------------------------------

class TestRestoreFromRecovery:
    def test_restores_objects_and_targets_original(self, qapp: object, json_file: Path, tmp_path: Path) -> None:
        src = Package(json_file)
        rec = src.write_recovery(tmp_path)
        restored = Package.restore_from_recovery(rec, json_file)
        assert restored.file == json_file.absolute()
        assert restored.numOfShells == src.numOfShells
        assert restored.numOfSubmodels == src.numOfSubmodels

    def test_reloads_supplementary_files_from_aasx(self, qapp: object, tmp_path: Path) -> None:
        original = Path(__file__).parent / "aas_files" / "IDTA 02023 _Template_CarbonFootprint.aasx"
        src = Package(original)
        assert len(list(src.fileStore)) > 0  # guard: fixture must carry supplementary files
        rec = src.write_recovery(tmp_path)
        restored = Package.restore_from_recovery(rec, original)
        assert len(list(restored.fileStore)) == len(list(src.fileStore))

    def test_damaged_original_keeps_objects(self, qapp: object, aasx_file: Path,
                                            tmp_path: Path) -> None:
        src = Package(aasx_file)
        rec = src.write_recovery(tmp_path)
        original = tmp_path / "damaged.aasx"
        original.write_bytes(b"no zip")
        restored = Package.restore_from_recovery(rec, original)
        assert restored.numOfSubmodels == src.numOfSubmodels
        assert restored.file == original

    def test_missing_original_warns_and_keeps_objects(self, qapp: object, json_file: Path, tmp_path: Path, caplog) -> None:
        src = Package(json_file)
        rec = src.write_recovery(tmp_path)
        missing = tmp_path / "gone.aasx"
        with caplog.at_level(logging.WARNING):
            restored = Package.restore_from_recovery(rec, missing)
        assert restored.numOfShells == src.numOfShells
        assert len(list(restored.fileStore)) == 0
        assert "supplementary files not recovered" in caplog.text


# ---------------------------------------------------------------------------
# find_recovery_files
# ---------------------------------------------------------------------------

class TestFindRecoveryFiles:
    def test_missing_dir_returns_empty(self, tmp_path: Path) -> None:
        assert find_recovery_files(tmp_path / "nope") == {}

    def test_returns_entry(self, tmp_path: Path) -> None:
        original = tmp_path / "model.json"
        _write_entry(tmp_path / "rec", "abc", original)
        result = find_recovery_files(tmp_path / "rec")
        assert result == {original.resolve(): tmp_path / "rec" / "abc.json"}

    def test_skips_entry_with_missing_data(self, tmp_path: Path) -> None:
        rec_dir = tmp_path / "rec"
        rec, _ = _write_entry(rec_dir, "abc", tmp_path / "model.json")
        rec.unlink()  # data gone, meta stays
        assert find_recovery_files(rec_dir) == {}

    def test_skips_corrupt_meta_and_logs(self, tmp_path: Path, caplog) -> None:
        rec_dir = tmp_path / "rec"
        rec_dir.mkdir()
        (rec_dir / "abc.json").write_text("{}")
        (rec_dir / "abc.meta.json").write_text("{ not json")
        with caplog.at_level(logging.WARNING):
            assert find_recovery_files(rec_dir) == {}
        assert "recovery meta" in caplog.text

    def test_newest_entry_of_a_file_wins(self, tmp_path: Path) -> None:
        """Two crashes before a save leave two writers' entries of one file."""
        import os

        original = tmp_path / "model.json"
        for newer, older in (("a1", "b2"), ("b2", "a1")):
            rec_dir = tmp_path / f"rec-{newer}"
            old, _ = _write_entry(rec_dir, older, original)
            new, _ = _write_entry(rec_dir, newer, original)
            os.utime(old, (1, 1))
            assert find_recovery_files(rec_dir) == {original.resolve(): new}

    def test_key_is_resolved(self, tmp_path: Path) -> None:
        sub = tmp_path / "sub"
        sub.mkdir()
        original = sub / "model.json"
        unresolved = sub / ".." / "sub" / "model.json"
        _write_entry(tmp_path / "rec", "abc", unresolved)
        assert original.resolve() in find_recovery_files(tmp_path / "rec")


# ---------------------------------------------------------------------------
# delete_recovery_file / cleanup_recovery_dir
# ---------------------------------------------------------------------------

class TestCleanup:
    def test_delete_recovery_file_removes_pair(self, tmp_path: Path) -> None:
        rec, meta = _write_entry(tmp_path, "abc", tmp_path / "model.json")
        delete_recovery_file(rec)
        assert not rec.exists()
        assert not meta.exists()

    def test_cleanup_keeps_only_requested(self, tmp_path: Path) -> None:
        keep_rec, keep_meta = _write_entry(tmp_path, "keep", tmp_path / "a.json")
        drop_rec, drop_meta = _write_entry(tmp_path, "drop", tmp_path / "b.json")
        (tmp_path / "leftover.tmp.json").write_text("stale")

        cleanup_recovery_dir(tmp_path, keep=[keep_rec])

        assert keep_rec.exists() and keep_meta.exists()
        assert not drop_rec.exists() and not drop_meta.exists()
        assert not (tmp_path / "leftover.tmp.json").exists()

    def test_cleanup_missing_dir_is_noop(self, tmp_path: Path) -> None:
        cleanup_recovery_dir(tmp_path / "nope")  # must not raise


# ---------------------------------------------------------------------------
# Startup of the main window
# ---------------------------------------------------------------------------

class TestStartup:
    @pytest.fixture
    def crashed(self, qapp, json_file: Path, tmp_path: Path, monkeypatch):
        """A file with a recovery from a crashed session, and the answers asked."""
        import shutil

        from PyQt6 import QtWebEngineWidgets  # noqa: F401
        from PyQt6.QtWidgets import QMessageBox

        from aas_editor import editorApp
        from aas_editor.settings.app_settings import AppSettings

        recDir = tmp_path / "recovery"
        monkeypatch.setattr(editorApp, "RECOVERY_DIR", recDir)
        crashedFile = tmp_path / "crashed.json"
        shutil.copy(json_file, crashedFile)
        Package(crashedFile).write_recovery(recDir)
        AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue([crashedFile.as_posix()])
        asked = []
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[1])
                            or QMessageBox.StandardButton.Yes)
        windows = []
        yield crashedFile, recDir, asked, windows
        monkeypatch.setattr(QMessageBox, "question",
                            lambda *a, **k: QMessageBox.StandardButton.Discard)
        for win in windows:
            win.close()
        AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue([])

    def test_file_argument_still_offers_restore(
        self, crashed, json_file, tmp_path
    ) -> None:
        from aas_editor.editorApp import EditorApp

        crashedFile, recDir, asked, windows = crashed
        other = tmp_path / "other.json"
        other.write_bytes(json_file.read_bytes())
        windows.append(EditorApp(str(other)))
        assert asked == ["Restore unsaved changes"]
        assert crashedFile.resolve() in {
            f.resolve() for f in windows[0].packTreeModel.openedFiles()
        }

    def test_changes_are_backed_up_while_the_file_is_gone(self, crashed) -> None:
        # e.g. deleted by another program, or its USB drive was removed
        from aas_editor.editorApp import EditorApp

        crashedFile, recDir, asked, windows = crashed
        windows.append(EditorApp())  # restores crashed.json: unsaved
        for file in [*recDir.glob("*.json"), crashedFile]:
            file.unlink()
        assert windows[0]._save_recovery_files()
        assert crashedFile.resolve() in find_recovery_files(recDir)

    def test_second_instance_keeps_recovery_of_first(self, crashed) -> None:
        from aas_editor.editorApp import EditorApp

        crashedFile, recDir, asked, windows = crashed
        windows.append(EditorApp())
        asked.clear()
        Package(crashedFile).write_recovery(recDir)  # the first instance's next tick
        windows.append(EditorApp())
        assert asked == []
        assert find_recovery_files(recDir)
        windows[1].close()  # its (empty) file list must not replace the first one's
        from aas_editor.settings.app_settings import AppSettings

        assert crashedFile in {
            Path(f) for f in AppSettings.AAS_FILES_TO_OPEN_ON_START.value()
        }

    def test_new_owner_skips_recovery_of_running_instance(
        self, crashed, json_file, tmp_path, monkeypatch
    ) -> None:
        from PyQt6.QtWidgets import QMessageBox

        from aas_editor.editorApp import EditorApp

        crashedFile, recDir, asked, windows = crashed
        first = EditorApp()  # owner: restores the crash
        windows.append(first)
        second = EditorApp()  # still running, with unsaved changes
        windows.append(second)
        other = tmp_path / "other.json"
        other.write_bytes(json_file.read_bytes())
        pack = Package(other)
        second.mainTreeView.add_pack_to_tree(pack)
        pack.changed = True
        second._save_recovery_files()
        ask = QMessageBox.question
        monkeypatch.setattr(QMessageBox, "question",
                            lambda *a, **k: QMessageBox.StandardButton.Discard)
        assert first.close()  # the second one goes on
        monkeypatch.setattr(QMessageBox, "question", ask)
        asked.clear()
        windows.append(EditorApp())  # the new owner
        assert asked == []  # not offered as if it had crashed
        assert other.resolve() in find_recovery_files(recDir)  # and not deleted


def test_restore_keeps_what_tolerant_opening_dropped(
    qapp, json_file: Path, tmp_path: Path
) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text(json_file.read_text().replace('"valueType": "xs:string"',
                                                    '"valueType": "xs:strin"', 1))
    pack = Package(broken, failsafe=True)
    assert pack.dropped
    rec = pack.write_recovery(tmp_path / "rec")
    restored = Package.restore_from_recovery(rec, broken)
    assert restored.dropped == pack.dropped
    assert restored.droppedFrom == broken.absolute()


def test_restore_after_save_as_keeps_where_drops_are(
    qapp, json_file: Path, tmp_path: Path
) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text(json_file.read_text().replace('"valueType": "xs:string"',
                                                    '"valueType": "xs:strin"', 1))
    pack = Package(broken, failsafe=True)
    pack.write(tmp_path / "copy.json")  # Save As
    rec = pack.write_recovery(tmp_path / "rec")
    restored = Package.restore_from_recovery(rec, tmp_path / "copy.json")
    assert restored.droppedFrom == broken.absolute()


def test_recovery_of_unlisted_file_is_offered(
    qapp, json_file: Path, tmp_path: Path, monkeypatch
) -> None:
    """E.g. a second instance crashed: its files are not in the session list."""
    import shutil

    from PyQt6.QtWidgets import QMessageBox

    from aas_editor import editorApp
    from aas_editor.editorApp import EditorApp
    from aas_editor.settings.app_settings import AppSettings

    recDir = tmp_path / "recovery"
    monkeypatch.setattr(editorApp, "RECOVERY_DIR", recDir)
    other = tmp_path / "other.json"
    shutil.copy(json_file, other)
    Package(other).write_recovery(recDir)
    AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue([])
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2])
                        or QMessageBox.StandardButton.Yes)
    win = EditorApp()
    try:
        assert len(asked) == 1 and "other.json" in asked[0]
        assert other.resolve() in {f.resolve() for f in win.packTreeModel.openedFiles()}
    finally:
        monkeypatch.setattr(QMessageBox, "question",
                            lambda *a, **k: QMessageBox.StandardButton.Discard)
        win.close()
        AppSettings.AAS_FILES_TO_OPEN_ON_START.setValue([])


def test_live_writers(qapp, tmp_path: Path) -> None:
    import socket

    from aas_editor.utils.recovery import liveWriters, writerLock

    running = writerLock(tmp_path, "running")
    assert running.tryLock(0)
    gone = tmp_path / "gone.writer.lock"  # left by a crash: its process is gone
    gone.write_text(f"999999\nAAS Manager\n{socket.gethostname()}\n")
    try:
        assert liveWriters(tmp_path) == {"running"}
        assert not gone.exists()
    finally:
        running.unlock()
