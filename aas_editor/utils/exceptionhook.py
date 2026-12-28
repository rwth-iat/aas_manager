import sys
import logging
import traceback
from PyQt6 import QtCore, QtWidgets

_on_crash_callback = None
_handling_exception = False


def set_crash_callback(cb):
    global _on_crash_callback
    _on_crash_callback = cb


def handle_exception(exc_type, exc_value, exc_traceback):
    """
    Solution from:
    https://stackoverflow.com/questions/6234405/logging-uncaught-exceptions-in-python
    - Ignore KeyboardInterrupt so a console python program can exit with Ctrl + C.
    """
    global _handling_exception

    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return

    if _handling_exception:
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return

    _handling_exception = True
    quit = False  # also when the box itself fails
    try:
        logging.error("Uncaught exception", exc_info=(exc_type, exc_value, exc_traceback))

        backedUp = False
        if _on_crash_callback is not None:
            try:
                backedUp = _on_crash_callback()
            except Exception:
                logging.exception("Backing up unsaved changes failed")

        box = QtWidgets.QMessageBox(None)
        box.setIcon(QtWidgets.QMessageBox.Icon.Critical)
        box.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # may quote text of a file
        box.setText(f"An unexpected error occurred: {exc_value}")
        box.setInformativeText(
            f"Unsaved changes {'were' if backedUp else 'could not be'} backed up. "
            "You can continue working; if something "
            "looks wrong, save to a new file and restart AAS Manager. Details are in "
            "the log; please report the bug via Help > Report Bug.")
        box.setDetailedText(
            "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        )
        quitButton = box.addButton(
            "Quit", QtWidgets.QMessageBox.ButtonRole.DestructiveRole
        )
        box.setDefaultButton(
            box.addButton("Continue", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        )
        box.exec()
        quit = box.clickedButton() == quitButton
    finally:
        _handling_exception = False

    if quit:
        sys.exit(1)


sys.excepthook = handle_exception
