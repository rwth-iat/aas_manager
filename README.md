<!-- PROJECT LOGO -->
<br />
<p align="center">
  <a href="https://github.com/rwth-iat/aas_manager">
    <img src="aas_editor/icons/full_logo3.svg" alt="Logo" width="240" height="80">
  </a>
  <p align="center">
    AAS Manager is a free, open source, cross-platform visual viewer/editor based on <a href="https://www.riverbankcomputing.com/software/pyqt/"><strong>PyQt</strong></a> Framework and <a href="https://github.com/eclipse-basyx/basyx-python-sdk"><strong>Eclipse BaSyx Python SDK</strong></a>
    <br />
    <br />
    <a href="https://github.com/rwth-iat/aas_manager/releases">Download</a>
    ·
    <a href="https://github.com/rwth-iat/aas_manager/issues">Report Bug</a>
    ·
    <a href="https://github.com/rwth-iat/aas_manager/issues">Request Feature</a>
  </p>
</p>



|                                                      Screenshots                                                      |                                                                                                                   |
| :--------------------------------------------------------------------------------------------------------------: | :----------------------------------------------------------------------------------------------------------------------------: |
|   ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/dark_theme.PNG) Dark theme        |        ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/light_theme.PNG) Light theme        |
|   ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/add_dialog.PNG) Dialog for creating objects   |   ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/edit_in_dialog.PNG) Dialog for value editing   |
|   ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/edit_in_cell.PNG) Edit value in the treetable cell   |   ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/columns_management.PNG) Columns management in the treetable   |
|   ![](https://github.com/rwth-iat/aas_manager/raw/master/screenshots/context_menu.PNG) Context menu of object in the treetable  |  |


## Features
- Open, edit and save AAS files as AASX, JSON and XML (AAS metamodel 3.1; 3.0 files are read as 3.1).
- Add submodels from 45+ bundled IDTA submodel templates; they are added as new instances with a new id.
- Edit objects in the tree, in dialogs or as JSON with schema check, autocomplete and quick fixes.
- Search all fields of all objects; check whole files against the AAS 3.1 schema in the Problems tab.
- Specific views for Digital Nameplate, Handover Documentation and Technical Data; plugins can add more.
- Open broken files tolerantly or repair them as text.
- Crash recovery of unsaved changes.
- Tools: Handover Documentation extraction from PDFs with an LLM.

For further information about the Asset Administration Shell, see the publication "Details of the Asset Administration Shell" [(Version 3) ](
https://www.plattform-i40.de/PI40/Redaktion/EN/Downloads/Publikation/Details_of_the_Asset_Administration_Shell_Part1_V3.html
) or [(Version 2)](
https://www.plattform-i40.de/PI40/Redaktion/EN/Downloads/Publikation/Details_of_the_Asset_Administration_Shell_Part1_V2.html
) by Plattform Industrie 4.0.

## Installation
### User version
You can find binaries of the editor for Windows, Linux and macOS in [the releases](https://github.com/rwth-iat/aas_manager/releases).

**macOS:** download the DMG for your Mac (`AppleSilicon` for M-chips, `Intel` otherwise), open it and drag *AAS Manager* to *Applications*.
The app is not notarized by Apple, so the first start shows "Apple could not verify 'AAS Manager'".
Click *Done*, open *System Settings → Privacy & Security*, click *Open Anyway* next to the AAS Manager message and confirm.
Later starts open normally.

### Development version
1. Clone the repo
   ```sh
   git clone https://github.com/rwth-iat/aas_manager.git
   ```
2. Install the requirements (Python 3.11 or newer), with [uv](https://docs.astral.sh/uv/)
   ```sh
   uv sync
   ```
   or with pip
   ```sh
   pip install .
   ```
   This installs the dependencies; the app itself runs from the cloned folder.
   If errors occur, try installing the packages one by one in the same order as the dependencies in `pyproject.toml`.
  
   **Linux Dependencies:**
   On some Linux distributions, you may encounter PyQt6-related errors when running the application. If this happens, you'll need to install missing system dependencies. See issue [#38](https://github.com/rwth-iat/aas_manager/issues/38) for detailed instructions and solutions.

3. Run ``main.py`` (``uv run python main.py``)

OR

3. Freeze an application into stand-alone executable
   ```sh
   pip install ".[build]"
   pyinstaller aas_manager.spec
   ```
4. Run the executable in ``dist`` folder

## Plugins
The item pane on the right shows an object in the tabs Detail, JSON and Specific.
The Specific tab shows the best matching custom view, and plugins can add such views.

A plugin is a `.py` file in the plugins folder: Help → Open Plugins Folder.
It is loaded at start; restart AAS Manager after adding or changing one.
Files starting with `_` are not loaded, so plugins can keep helpers in them.
A plugin that fails is skipped; the status bar names it, and `log.log` beside the plugins folder holds the error.
Plugins are ordinary Python with the rights of the app: only add plugins you trust.

A view class defines `match(obj)`, `createWidget(parent)` and `showItem(index)`.
`match` returns 0 for objects the view is not for, and higher numbers for a better fit.
Typical scores: 100 for the exact semanticId of a submodel version, 50 for another version, 10 for a generic view per object type.
If several views match, the best is shown and the others can be chosen in the tab.

Example: a view that shows a Property's value in large letters.
```python
from basyx.aas import model
from PyQt6.QtWidgets import QLabel

from aas_editor.settings.app_settings import OBJECT_ROLE
from aas_editor.views import ItemView, registerView


@registerView
class BigValueView(ItemView):
    name = "Big value"

    @staticmethod
    def match(obj) -> int:
        return 10 if isinstance(obj, model.Property) else 0

    def createWidget(self, parent):
        label = QLabel(parent)
        label.setStyleSheet("font-size: 32pt;")
        return label

    def showItem(self, index):
        self.widget.setText(str(index.data(OBJECT_ROLE).value))
```

## License
GPLv3. See [LICENSE](LICENSE).

## Contact
If you have any questions, please contact [Igor Garmaev](https://github.com/zrgt): [i.garmaev@iat.rwth-aachen.de](mailto:i.garmaev@iat.rwth-aachen.de)