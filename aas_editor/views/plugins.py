#  Copyright (C) 2026  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
"""Load plugins: .py files in the plugins folder, run once at start.

A plugin registers its views with aas_editor.views.registerView. It is
ordinary Python with the rights of the app, like any add-on.
"""
import importlib.util
import logging
import sys
import traceback
from pathlib import Path
from typing import List, Tuple


def loadPlugins(folder: Path) -> List[Tuple[Path, str]]:
    """Run each plugin file; a broken one is skipped. Returns (file, error) pairs."""
    errors = []
    if not folder.is_dir():
        return errors
    for file in sorted(folder.glob("*.py")):
        if file.name.startswith("_"):  # helpers for plugins, imported by them
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                f"aas_manager_plugin_{file.stem}", file)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module  # dataclasses and pickle look it up there
            spec.loader.exec_module(module)
            logging.info(f"Plugin loaded: {file}")
        except (Exception, SystemExit) as e:  # a plugin must not stop the app
            sys.modules.pop(f"aas_manager_plugin_{file.stem}", None)
            logging.error(f"Plugin failed: {file}\n{traceback.format_exc()}")
            errors.append((file, f"{type(e).__name__}: {e}"))
    return errors
