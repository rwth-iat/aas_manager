#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/
import datetime
import typing
from dataclasses import dataclass
from email.utils import parseaddr
from importlib.metadata import metadata
from pathlib import Path

import tomllib
from PyQt6.QtCore import QSize, QSettings, QDir
from PyQt6.QtGui import QFont, QIcon
from PyQt6 import QtCore

from aas_editor.settings.util_constants import NOT_GIVEN

# Anchor: aas_editor/ package directory (this file lives in aas_editor/settings/)
_PACKAGE_DIR = Path(__file__).resolve().parent.parent


def _register_search_path(path: Path) -> Path:
    QDir.addSearchPath('themes', str(path))
    return path


SUBMODEL_TEMPLATES_FOLDER = _PACKAGE_DIR / "submodel_templates"



def readProject(pyproject: Path) -> dict:
    """Project table of pyproject.toml, from package metadata when installed."""
    if pyproject.is_file():  # source checkout and PyInstaller bundle
        return tomllib.loads(pyproject.read_text(encoding="utf-8"))
    meta = metadata("aas_editor")
    name, email = parseaddr(meta["Author-email"])
    urls = dict(url.split(", ", 1) for url in meta.get_all("Project-URL"))
    return {"project": {"version": meta["Version"], "description": meta["Summary"],
                        "authors": [{"name": name, "email": email}],
                        "urls": urls, "license": {"text": meta["License"]}}}


PYPROJECT_TOML = readProject(_PACKAGE_DIR.parent / "pyproject.toml")

VERSION = PYPROJECT_TOML["project"]["version"]
APPLICATION_NAME = "AAS Manager"
APPLICATION_INFO = PYPROJECT_TOML["project"]["description"]
COPYRIGHT_YEAR = datetime.datetime.now().year
CONTRIBUTORS = ", ".join([f"{author['name']}: {author['email']}" for author in PYPROJECT_TOML["project"]["authors"]])
DEVELOPER_WEB = "www.iat.rwth-aachen.de"
CONTACT = PYPROJECT_TOML["project"]["authors"][0]["email"]
REPORT_ERROR_LINK = PYPROJECT_TOML["project"]["urls"]["Issues"]
APPLICATION_LINK = PYPROJECT_TOML["project"]["urls"]["Homepage"]
IAT = "IAT"
LICENSE = PYPROJECT_TOML["project"]["license"]["text"]
AAS_METAMODEL_VERSION = "3.1"

WINDOW_TITLE = f"{APPLICATION_NAME} {VERSION} (Metamodel V{AAS_METAMODEL_VERSION})"

TOOLBARS_HEIGHT = 30
ATTR_COLUMN_WIDTH = 200

DEFAULT_MAINWINDOW_SIZE = QSize(1194, 624)
MAX_FONT_SIZE = 60
MIN_FONT_SIZE = 6
DEFAULT_FONT = QFont()
DEFAULT_FONT.setWeight(QFont.Weight.Normal)
DEFAULT_FONT.setPointSize(12)

MAX_UNDOS = 50  # steps of all files and views together
MAX_RECENT_FILES = 10
MAX_SIGNS_TO_SHOW = 1000

# Custom roles
PACKAGE_ROLE = 1010
NAME_ROLE = 1020
COLUMN_NAME_ROLE = 1025
OBJECT_ROLE = 1030
PARENT_OBJ_ROLE = 1040
PACK_ITEM_ROLE = 1050
LINKED_ITEM_ROLE = 1060
IS_LINK_ROLE = 1070
IS_MEDIA_ROLE = 1080
IS_URL_MEDIA_ROLE = 1090
MEDIA_CONTENT_ROLE = 1100
OPENED_PACKS_ROLE = 1110
OPENED_FILES_ROLE = 1120
ADD_ITEM_ROLE = 1130
CLEAR_ROW_ROLE = 1140
UPDATE_ROLE = 1150
COPY_ROLE = 1155
UNDO_ROLE = 1160
REDO_ROLE = 1170
DATA_CHANGE_FAILED_ROLE = 1180
TYPE_ROLE = 1190
TYPE_HINT_ROLE = 1200
TYPE_CHECK_ROLE = 1210

# Columns
OBJECT_COLUMN_NAME = "object"
OBJECT_VALUE_COLUMN_NAME = "object value"
TYPE_COLUMN_NAME = "type"
TYPEHINT_COLUMN_NAME = "typehint"

DEFAULT_COLUMNS_IN_DETAILED_INFO = (OBJECT_COLUMN_NAME, OBJECT_VALUE_COLUMN_NAME, TYPE_COLUMN_NAME, TYPEHINT_COLUMN_NAME)
DEFAULT_COLUMNS_IN_PACKS_TABLE = (OBJECT_COLUMN_NAME, OBJECT_VALUE_COLUMN_NAME, TYPE_COLUMN_NAME, TYPEHINT_COLUMN_NAME)
DEFAULT_COLUMNS_IN_PACKS_TABLE_TO_SHOW = (OBJECT_COLUMN_NAME, TYPE_COLUMN_NAME)
ATTRIBUTE_COLUMN = 0
VALUE_COLUMN = 1
TYPE_COLUMN = 2
TYPE_HINT_COLUMN = 3

# Files
def dropPickles(file: Path) -> None:
    """Delete settings stored as Python pickles (older versions kept the open
    files so). Qt converts all settings when it loads the file, and a pickle
    this Python cannot load (3.13 names pathlib._local, unknown to 3.12)
    aborts the app."""
    if file.is_file():
        lines = file.read_bytes().splitlines(keepends=True)
        kept = [line for line in lines if b"PyQt_PyObject" not in line]
        if len(kept) < len(lines):
            try:
                file.write_bytes(b"".join(kept))
            except OSError:
                pass  # read-only: Qt still reads it, only another Python's pickle aborts


# Qt loads the file when a QSettings on it is built: take its path from a
# sibling, so the pickles are gone before
SETTINGS_FILE = Path(QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                               IAT, "path").fileName()).with_name(f"{APPLICATION_NAME}.ini")
dropPickles(SETTINGS_FILE)
# Per-user location: app updates and read-only install folders must not lose settings or recovery data
SETTINGS = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, IAT, APPLICATION_NAME)
RECOVERY_DIR = SETTINGS_FILE.with_suffix("") / "recovery"
LOG_FILE = SETTINGS_FILE.with_suffix("") / "log.log"
# Plugins: .py files that register views, loaded at start
PLUGINS_DIR = SETTINGS_FILE.with_suffix("") / "plugins"
# Interval between periodic recovery writes, so a native crash loses at most this
# window of edits.
RECOVERY_INTERVAL_MS = 300_000
THEMES_FOLDER = _register_search_path(_PACKAGE_DIR / "themes")
ICONS_FOLDER = _register_search_path(_PACKAGE_DIR / "icons")

# Themes
APP_LOGO = QIcon(str(ICONS_FOLDER / 'logo.svg'))
DEFAULT_THEME = "grey"


@dataclass(order=True)
class Setting:
    name: str
    default: typing.Any = NOT_GIVEN
    type: typing.Type = NOT_GIVEN
    display_name: typing.Optional[str] = None
    description: str = ""
    options: dict[str: object] = NOT_GIVEN

    def setValue(self, value):
        return SETTINGS.setValue(self.name, value)

    def value(self):
        args = [self.name]
        if self.default != NOT_GIVEN:
            args.append(self.default)
        if self.type != NOT_GIVEN:
            args.append(self.type)
        try:
            return SETTINGS.value(*args)
        except TypeError:  # stored value is damaged, not of this type
            return self.default

    def isSet(self) -> bool:
        return SETTINGS.contains(self.name)


class AppSettings:
    THEME = Setting('theme', DEFAULT_THEME, str)
    SIZE = Setting('size', DEFAULT_MAINWINDOW_SIZE, QSize)
    ORIENTATION = Setting("orientation", QtCore.Qt.Orientation.Horizontal, int)
    LEFT_ZONE_SIZE = Setting('leftZoneSize', QSize(300, 624), QSize)
    RIGHT_ZONE_SIZE = Setting('rightZoneSize', QSize(300, 624), QSize)
    AAS_FILES_TO_OPEN_ON_START = Setting('openedAasFiles', [], list)
    FONTSIZE_FILES_VIEW = Setting('fontSizeFilesView', DEFAULT_FONT.pointSize(), int)
    FONTSIZE_DETAILED_VIEW = Setting('fontSizeDetailedView', DEFAULT_FONT.pointSize(), int)
    PACKTREEVIEW_HEADER_STATE = Setting('packTreeViewHeaderState', None)
    TABTREEVIEW_HEADER_STATE = Setting('tabTreeViewHeaderState', None)

    DEFAULT_NEW_FILETYPE = Setting(
        name='defaultNewFileType',
        display_name="Standard initialisation file type",
        description="Choose the file type that is used per default when creating a new file.",
        options={
            "json": "json",
            "xml": "xml",
            "aasx": "aasx",
        },
        default="json",
        type=str
    )
    WRITE_JSON_IN_AASX = Setting(
        name='writeJsonInAasx',
        display_name="Write JSON in AASX",
        description="If enabled, JSON parts are created in the AASX file instead of XML parts.",
        options={"JSON": True, "XML": False},
        default=False,
        type=bool
    )
    ALL_SUBMODEL_REFS_TO_AAS = Setting(
        name='allSubmodelRefsToAas',
        display_name="Automatically add refs of existing submodels to AAS when saving file",
        description="If enabled, when saving a file that contains exactly one AAS, all existing submodels are automatically added as references to that AAS.",
        options={"Yes": True, "No": False},
        default=True,
        type=bool
    )
    WRITE_PRETTY_JSON = Setting(
        name='writePrettyJson',
        display_name="Write Pretty JSON",
        description="If enabled, JSON files are saved in pretty format with indentation.",
        options={"Yes": True, "No": False},
        default=True,
        type=bool
    )
    SORT_KEYS_IN_JSON = Setting(
        name="sortKeysInJson",
        display_name="Sort Keys in JSON",
        description="If enabled, JSON files are saved with their keys ordered alphabetically.",
        options={"Yes": True, "No": False},
        default=True,
        type=bool
    )

    CHECK_FOR_UPDATES = Setting(
        name="checkForUpdates",
        display_name="Check for updates on start",
        description="If enabled, AAS Manager asks GitHub once a day on start whether a newer release exists.",
        options={"Yes": True, "No": False},
        default=False,
        type=bool
    )
    TOOLBAR_HIDDEN_BUTTONS = Setting("toolbarHiddenButtons", ["Save"], list)
    LAST_UPDATE_CHECK = Setting("lastUpdateCheck", 0.0, float)  # Unix time

    SETTINGS_TO_CHOOSE_BY_USER = [DEFAULT_NEW_FILETYPE, WRITE_JSON_IN_AASX, ALL_SUBMODEL_REFS_TO_AAS, WRITE_PRETTY_JSON,
                                  SORT_KEYS_IN_JSON, CHECK_FOR_UPDATES]
