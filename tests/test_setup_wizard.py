"""Setup wizard: the R row and the 'Download R' button (R itself is not needed: check_setup is replaced)."""
import sys

import pytest

from cytoflowgui import setup_wizard
from cytoflowgui.services.rinfo import SetupStatus


def _dialog(monkeypatch, status: SetupStatus):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(setup_wizard, "check_setup", lambda cran, bioc: status)
    monkeypatch.setattr(setup_wizard, "discover", lambda folder: [])
    dlg = setup_wizard.SetupDialog()
    dlg._worker.wait()
    app.processEvents()                   # the result of the worker thread is delivered to the dialog
    return dlg


@pytest.mark.skipif(sys.platform != "win32", reason="the R ZIP is a Windows download")
def test_without_r_the_dialog_points_to_the_r_zip(monkeypatch):
    dlg = _dialog(monkeypatch, SetupStatus(rscript=None))
    text = dlg.rows["r"][1].text()
    assert "R ZIP" in text and setup_wizard.R_UNZIP_DIR in text and "Re-check" in text
    assert "cran.r-project.org" not in text


@pytest.mark.skipif(sys.platform != "win32", reason="the R ZIP is a Windows download")
def test_download_button_opens_the_release_page(monkeypatch):
    opened = []
    monkeypatch.setattr(setup_wizard.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    dlg = _dialog(monkeypatch, SetupStatus(rscript=None))
    dlg.dl_r_btn.click()
    assert opened == ["https://github.com/SamGG/cytoflowgui/releases/latest"]
    assert "ZIP" in dlg.dl_r_btn.toolTip()


def test_the_unzip_folder_is_where_the_application_looks_for_r():
    """R unzipped there is found without any setting: rinfo globs LOCALAPPDATA\\Programs\\R\\R-*\\bin\\Rscript.exe."""
    from cytoflowgui.services import rinfo
    src = open(rinfo.__file__, encoding="utf-8").read()
    assert 'Path(os.environ["LOCALAPPDATA"]) / "Programs"' in src and 'glob("R/R-*/bin/Rscript.exe")' in src
    assert setup_wizard.R_UNZIP_DIR.endswith(r"Programs\R")
