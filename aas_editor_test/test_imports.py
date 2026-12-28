import os
import subprocess
import sys
from pathlib import Path


def testImportWithoutQApplication() -> None:
    """Modules must import before a QApplication exists (pytest collection)."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            # conftest first: keeps the import out of the developer's settings
            "import aas_editor_test.conftest, aas_editor.dialogs, aas_editor.editorApp",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=Path(__file__).parents[1],  # repo root, so aas_editor is importable
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
