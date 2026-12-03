import json
import logging
from pathlib import Path
from typing import Collection, Iterable

from PyQt6.QtCore import QLockFile

WRITER_LOCK_SUFFIX = ".writer.lock"


def writerLock(recovery_dir: Path, writer: str) -> QLockFile:
    """The lock a running instance holds while it writes recovery files."""
    lock = QLockFile((recovery_dir / f"{writer}{WRITER_LOCK_SUFFIX}").as_posix())
    lock.setStaleLockTime(0)  # stale only if its process is gone
    return lock


def liveWriters(recovery_dir: Path) -> set:
    """Instances still running; locks of gone ones are removed."""
    live = set()
    for lock_file in recovery_dir.glob(f"*{WRITER_LOCK_SUFFIX}"):
        writer = lock_file.name.removesuffix(WRITER_LOCK_SUFFIX)
        lock = writerLock(recovery_dir, writer)
        if lock.tryLock(0):
            lock.unlock()  # its instance is gone: removes the file
        else:
            live.add(writer)
    return live


def find_recovery_files(recovery_dir: Path, skipWriters: Collection[str] = ()) -> dict:
    """Return {original_path: recovery_path} for all valid recovery entries.

    skipWriters: instances still running; their entries are in use, not left over.
    """
    result = {}
    if not recovery_dir.exists():
        return result
    for meta_file in recovery_dir.glob("*.meta.json"):
        try:
            with open(meta_file, encoding="utf-8") as f:
                meta = json.load(f)
            if meta.get("writer") in skipWriters:
                continue
            # resolve() so the key matches the resolved open-file paths restore
            # compares against; an unresolved symlink/'..' would miss the match.
            original = Path(meta["original_path"]).resolve()
            recovery = recovery_dir / meta["recovery_filename"]
            # Two crashes before a save leave two entries of the file: newest wins
            if recovery.exists() and (
                original not in result
                or recovery.stat().st_mtime > result[original].stat().st_mtime
            ):
                result[original] = recovery
        except Exception:
            # Corrupt/unreadable meta: skip it, but log so a user who lost
            # recovery has a diagnostic instead of silence.
            logging.warning("Skipping unreadable recovery meta file: %s", meta_file, exc_info=True)
            continue
    return result


def delete_recovery_file(recovery_path: Path) -> None:
    """Delete a recovery data file and its sidecar .meta.json."""
    recovery_path.unlink(missing_ok=True)
    (recovery_path.parent / f"{recovery_path.stem}.meta.json").unlink(missing_ok=True)


def cleanup_recovery_dir(recovery_dir: Path, keep: Iterable[Path] = (),
                         skipWriters: Collection[str] = ()) -> None:
    """Delete all files in the recovery dir except `keep` (and their .meta.json).

    `keep` holds recovery files of just-restored, not-yet-saved packages; the rest
    (declined, orphaned, leftover .tmp) are swept so the dir does not grow unbounded.
    Entries of skipWriters, instances still running, are kept too.
    """
    if not recovery_dir.exists():
        return
    inUse = set(find_recovery_files(recovery_dir).values()) - \
        set(find_recovery_files(recovery_dir, skipWriters).values())
    keep_names = set()
    for rec in [*keep, *inUse]:
        keep_names.add(rec.name)
        keep_names.add(f"{rec.stem}.meta.json")
        keep_names.add(f"{rec.stem}.tmp.json")
    for entry in recovery_dir.iterdir():
        if entry.is_file() and entry.name not in keep_names and entry.suffix != ".lock":
            entry.unlink(missing_ok=True)
