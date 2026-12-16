"""cytoflowgui main window: builds one menu per plugin category (Category > Tool) from the installed plugins."""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton

from . import __version__, tooltips
from .api import ToolContext
from .plugin_dialog import create_plugin_flow
from .registry import discover, load_tool
from .run_ui import RunLogDialog
from .services.runmanager import RunManager
from .services.settings import (data_dir, keep_script, ordered_categories, plugins_dir, set_category_order,
                                set_keep_script, settings)
from .services.steps import Step
from .services.updater import UpdateResult, schedule_app_update
from .services.workspace import Workspace, clear_recent, recent_workspaces
from .setup_wizard import SetupDialog
from .steps_panel import StepsPanel
from .theme import DEFAULT_THEME, apply_theme, style_menu_bar, style_status_bar
from .update_dialog import UpdateDialog, start_check
from .widgets import CategoryOrderDialog, PreferencesDialog
from .workspace_options_ui import WorkspaceOptionsDialog
from .workspace_ui import browse_flow, choose_workspace, new_workspace_flow, open_path, reopen_last


class MainWindow(QMainWindow):
    def __init__(self, startup: bool = True):
        super().__init__()
        self.setWindowTitle("cytoflowgui")
        self.resize(720, 460)
        self.setCentralWidget(QLabel("Choose a tool from the category menus.",
                                     alignment=Qt.AlignmentFlag.AlignCenter))
        self._update_result: UpdateResult | None = None
        self._checker = None
        self.workspace: Workspace | None = None
        self._tool_name: str | None = None
        self.runs = RunManager(self)
        self.runs.keep_script = keep_script()
        self.ctx = ToolContext(lambda: self.workspace, self.runs)
        self._logs: dict[str, RunLogDialog] = {}
        self.runs.run_started.connect(self._on_run_started)
        self.runs.run_output.connect(lambda sid, text: self._logs[sid].append(text) if sid in self._logs else None)
        self.runs.run_finished.connect(self._on_run_finished)
        self.runs.interactive_ready.connect(lambda sid, url: QDesktopServices.openUrl(QUrl(url)))
        self.runs.changed.connect(self._refresh_runs_button)
        self.runs.registry_state.connect(self._on_registry_state)
        self.steps_panel = StepsPanel(self.runs, self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.steps_panel)
        self.steps_panel.hide()
        self.steps_panel.use_as_input.connect(self._use_step_as_input)
        self.steps_panel.rerun_requested.connect(self._rerun_step)
        self.runs.reconciled.connect(self._on_reconciled)
        self._panel_placed = False                 # the panel was given its window since it was last shown
        self._placing = False
        self.steps_panel.visibilityChanged.connect(self._remember_panel)
        self.steps_panel.topLevelChanged.connect(
            lambda floating: settings().setValue("ui/steps_panel_floating", "1" if floating else "0"))
        QApplication.instance().aboutToQuit.connect(self._shutdown)

        self.update_btn = QPushButton()
        self.update_btn.setFlat(True)
        self.update_btn.hide()
        self.update_btn.clicked.connect(lambda: self.open_updates(self._update_result))
        self.ws_btn = QPushButton()                  # full path of the workspace, click = open the folder
        self.ws_btn.setFlat(True)
        self.ws_btn.clicked.connect(self.show_workspace_folder)
        self.runs_btn = QPushButton()                # "2 steps running": click for the list
        self.runs_btn.setFlat(True)
        self.runs_btn.hide()
        self.runs_btn.clicked.connect(self._show_runs_menu)
        self.statusBar().addPermanentWidget(self.runs_btn)
        self.statusBar().addPermanentWidget(self.ws_btn)
        self.statusBar().addPermanentWidget(self.update_btn)

        ws_menu = self.menuBar().addMenu("&Workspace")
        ws_menu.addAction("New workspace…", self.new_workspace)
        ws_menu.addAction("Open workspace…", self.open_workspace)
        self.recent_menu = ws_menu.addMenu("Recent workspaces")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.close_act = ws_menu.addAction("Close workspace", self.close_workspace)
        self.show_act = ws_menu.addAction("Show in file manager", self.show_workspace_folder)
        ws_menu.addSeparator()
        self.options_act = ws_menu.addAction("Workspace options…", self.open_workspace_options)
        ws_menu.addSeparator()
        self.panel_act = self.steps_panel.toggleViewAction()
        self.panel_act.setText("Steps panel")
        ws_menu.addAction(self.panel_act)
        self.repair_act = ws_menu.addAction("Repair steps registry…", self.repair_registry)

        self.tool_menus: list = []                   # one top-level menu per plugin category
        self.help_menu = help_menu = self.menuBar().addMenu("?")
        for text, slot in (("Check for updates…", lambda: self.open_updates()),
                           ("Check setup…", self.check_setup),
                           ("Preferences…", self.open_preferences),
                           ("Plugins", None),
                           ("About", lambda: QMessageBox.about(
                               self, "About", f"cytoflowgui {__version__}"))):
            if slot is None:
                self._build_plugins_menu(help_menu.addMenu(text))
                continue
            a = QAction(text, self)
            a.setMenuRole(QAction.MenuRole.NoRole)
            a.triggered.connect(slot)
            help_menu.addAction(a)
        style_menu_bar(self.menuBar())
        style_status_bar(self.statusBar())

        self.build_tools_menu()
        self._refresh_workspace_ui()
        if startup:                                # tests pass startup=False
            QTimer.singleShot(0, self._startup)

    def open_preferences(self):
        if PreferencesDialog(self).exec():
            tool = self.centralWidget()
            if hasattr(tool, "preferences_changed"):
                tool.preferences_changed()

    def open_workspace_options(self):
        if not self.workspace:
            return
        if WorkspaceOptionsDialog(self.workspace, self).exec():
            tool = self.centralWidget()
            if hasattr(tool, "workspace_options_changed"):
                tool.workspace_options_changed()

    # ---- startup sequence
    def _startup(self):
        """Not ready (first start: setup never completed or no usable plugin): only a guide to the first steps,
        which the user takes on their own; no dialog, no workspace, no update check. Ready: reopen the last
        workspace (else the chooser), then the daily update check."""
        self._report_last_update()
        if not self.ready():
            self.show_no_workspace()
            return
        self.set_workspace(reopen_last(self) or choose_workspace(self))
        self._background_check()

    @staticmethod
    def setup_done() -> bool:
        return str(settings().value("setup/completed", "0")) == "1"

    @staticmethod
    def plugins_installed() -> bool:
        return any(m.error is None for m in discover(plugins_dir()))

    def ready(self) -> bool:
        """The setup was completed once and at least one plugin can be used."""
        return self.setup_done() and self.plugins_installed()

    def guide_text(self) -> str:
        """The first steps, those done ticked."""
        def step(n: int, done: bool, text: str) -> str:
            mark = "&#10003;" if done else f"{n}."
            return f"<p>{mark} {text}</p>"
        return ("<h3>Welcome to cytoflowgui</h3><p>To get started:</p>"
                + step(1, self.setup_done(), "<b>? &gt; Check setup…</b> finds R, its packages and Pandoc, and "
                                             "helps install what is missing.")
                + step(2, self.plugins_installed(), "<b>? &gt; Check for updates…</b> installs the tools "
                                                    "(plugins).")
                + step(3, False, "<b>Workspace &gt; New workspace…</b> or <b>Open workspace…</b> to start "
                                 "working."))

    def show_no_workspace(self):
        """The central area without a workspace: the guide to the first steps until the app is ready."""
        if self.ready():
            label = QLabel("Open or create a workspace (Workspace menu).", alignment=Qt.AlignmentFlag.AlignCenter)
        else:
            label = QLabel(self.guide_text(), alignment=Qt.AlignmentFlag.AlignCenter)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setWordWrap(True)
            label.setObjectName("first_steps")
        self.setCentralWidget(label)

    def _refresh_guide(self):
        """After Check setup or the updates: the guide follows, while no workspace is open."""
        if self.workspace is None and self.centralWidget().objectName() == "first_steps":
            self.show_no_workspace()

    def check_setup(self):
        SetupDialog(self).exec()
        self._refresh_guide()

    def _report_last_update(self):
        f = data_dir() / "last_update.json"
        if not f.is_file():
            return
        try:
            info = json.loads(f.read_text(encoding="utf-8"))
            f.unlink()
        except Exception:  # noqa: BLE001
            return
        if info.get("ok"):
            QMessageBox.information(self, "Updated", f"cytoflowgui was updated to {info.get('version')}.")
        else:
            QMessageBox.warning(self, "Update failed",
                                f"The application update could not be installed.\nDetails: {info.get('log')}")

    # ---- workspace
    def _release_workspace(self):
        if self.workspace:
            self.workspace.close()

    def _shutdown(self):
        """Application exit: cancel the running steps, close the books, release the workspace."""
        self._save_panel_geometry()
        self.runs.shutdown()
        self._release_workspace()

    def _remember_panel(self, visible: bool):
        if self._placing:                          # moving the panel hides and shows it again: no choice
            return
        if self.workspace:                       # hidden because there is no workspace: not a choice
            settings().setValue("ui/steps_panel", "1" if visible else "0")
        if visible and not self._panel_placed:
            self._panel_placed = True
            self._place_panel()
        elif not visible and self._panel_placed:
            self._save_panel_geometry()
            self._panel_placed = False

    def _place_panel(self) -> None:
        """The steps panel opens as its own window, detached from the main window, where and as large as
        it was last time. Docking it back (double-click on its title) is remembered."""
        s, panel = settings(), self.steps_panel
        if str(s.value("ui/steps_panel_floating", "1")) == "0":
            return
        self._placing = True
        try:
            panel.setFloating(True)
            rect = self._saved_panel_rect(s.value("ui/steps_panel_rect"))
            if rect is not None:
                panel.setGeometry(rect)
            else:
                main = self.frameGeometry()
                panel.resize(520, max(400, min(720, main.height() - 120)))
                panel.move(main.right() - panel.width() - 24, main.top() + 90)
        finally:
            self._placing = False

    @staticmethod
    def _saved_panel_rect(text) -> QRect | None:
        """The remembered "x,y,width,height", if it is still on a screen (a monitor may be gone)."""
        try:
            x, y, w, h = (int(v) for v in str(text).split(","))
        except ValueError:
            return None
        rect = QRect(x, y, w, h)
        on_screen = any(s.availableGeometry().intersected(rect).width() >= 100 and
                        s.availableGeometry().intersected(rect).height() >= 60
                        for s in QApplication.screens())
        return rect if w > 0 and h > 0 and on_screen else None

    def _save_panel_geometry(self) -> None:
        if self._panel_placed and self.steps_panel.isFloating():
            g = self.steps_panel.geometry()
            settings().setValue("ui/steps_panel_rect", f"{g.x()},{g.y()},{g.width()},{g.height()}")

    def _on_reconciled(self, report: dict):
        n, m = len(report["interrupted"]), len(report["missing"])
        parts = ([f"{n} step(s) marked interrupted"] if n else []) + ([f"{m} step folder(s) missing"] if m else [])
        self.statusBar().showMessage("Workspace check: " + ", ".join(parts), 12000)

    def repair_registry(self):
        if QMessageBox.question(self, "Repair registry", "Rebuild steps.tsv from the step folders?\n"
                                "Folders with a step ID but no readable step.json are adopted.") != QMessageBox.StandardButton.Yes:
            return
        try:
            r = self.runs.repair()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Repair registry", str(e))
            return
        lines = [f"Adopted: {', '.join(r['adopted']) or 'none'}", f"Interrupted: {', '.join(r['interrupted']) or 'none'}",
                 f"Missing folders: {', '.join(r['missing']) or 'none'}"]
        if r["lineage_issues"]:
            lines.append("Lineage issues:\n  " + "\n  ".join(r["lineage_issues"]))
        QMessageBox.information(self, "Registry repaired", "\n".join(lines))

    def _rerun_step(self, step_id: str):
        reg = self.runs.registry
        step = reg.steps.get(step_id) if reg else None
        manifest = next((m for m in discover(plugins_dir()) if m.id == step.plugin), None) if step else None
        if not manifest or manifest.error:
            QMessageBox.warning(self, "Re-run", f"The tool '{step.plugin if step else '?'}' is not available.")
            return
        self.open_tool(manifest)
        tool = self.centralWidget()
        if not getattr(tool, "supports_rerun", False):
            QMessageBox.information(self, "Re-run", "This tool cannot restore its parameters yet.")
            return
        warns = tool.rerun(step)
        self.statusBar().showMessage(f"Parameters of step {step.id} restored: edit them and press Run", 10000)
        if warns:
            QMessageBox.warning(self, "Re-run", "\n".join(warns))

    def _use_step_as_input(self, step_id: str):
        tool = self.centralWidget()
        if not hasattr(tool, "use_step_as_input"):
            QMessageBox.information(self, "Use as input", "Open a tool first, then choose the step.")
        elif not tool.use_step_as_input(step_id):
            QMessageBox.information(self, "Use as input", "This tool has no input that takes a step output.")

    def _tool_running(self) -> bool:
        return bool(self.runs.running())

    def closeEvent(self, event):
        n = len(self.runs.running())
        if n and QMessageBox.question(
                self, "Steps running",
                f"{n} step{'s are' if n > 1 else ' is'} still running. Quit and cancel "
                f"{'them' if n > 1 else 'it'}?") != QMessageBox.StandardButton.Yes:
            event.ignore()
            return
        event.accept()

    def set_workspace(self, ws: Workspace | None):
        """Make `ws` the active workspace (None = no workspace). The new lock is taken before the old one is released."""
        if ws is None:
            return
        self.runs.set_workspace(ws)
        old, self.workspace = self.workspace, ws
        self._tool_name = None
        if old:
            old.close()
        self.setCentralWidget(QLabel("Choose a tool from the category menus.",
                                     alignment=Qt.AlignmentFlag.AlignCenter))
        self._refresh_workspace_ui()

    def _refresh_workspace_ui(self):
        ws = self.workspace
        mode = "  [read-only]" if ws and ws.read_only else ""
        tool = f" — {self._tool_name}" if self._tool_name else ""
        self.setWindowTitle(f"{ws.name}{mode}{tool} — cytoflowgui" if ws else "cytoflowgui")
        self.ws_btn.setText(f"Workspace: {ws.root}{mode}" if ws else "No workspace (Workspace menu)")
        self.ws_btn.setToolTip("Click to open the workspace folder" if ws else "")
        for menu in self.tool_menus:
            menu.setEnabled(ws is not None)
        self.panel_act.setEnabled(ws is not None)
        self.repair_act.setEnabled(ws is not None)
        self.options_act.setEnabled(ws is not None)
        self.steps_panel.setVisible(ws is not None and str(settings().value("ui/steps_panel", "1")) != "0")
        self.close_act.setEnabled(ws is not None)
        self.show_act.setEnabled(ws is not None)

    def _can_leave_workspace(self) -> bool:
        if self._tool_running():
            QMessageBox.warning(self, "Workspace", "A tool is still running. Wait for it to finish "
                                                   "before changing workspace.")
            return False
        return True

    def new_workspace(self):
        if self._can_leave_workspace():
            self.set_workspace(new_workspace_flow(self))

    def open_workspace(self):
        if self._can_leave_workspace():
            self.set_workspace(choose_workspace(self))

    def open_workspace_path(self, path: str):
        if not self._can_leave_workspace():
            return
        if self.workspace and Path(path).resolve() == self.workspace.root:
            return
        self.set_workspace(open_path(self, path))

    def close_workspace(self):
        if not self.workspace or not self._can_leave_workspace():
            return
        self.runs.set_workspace(None)
        self._release_workspace()
        self.workspace = None
        self._tool_name = None
        self.show_no_workspace()
        self._refresh_workspace_ui()

    def show_workspace_folder(self):
        if self.workspace:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.workspace.root)))

    def _fill_recent_menu(self):
        menu = self.recent_menu
        menu.clear()
        recent = recent_workspaces()
        if not recent:
            menu.addAction("(none)").setEnabled(False)
            return
        for p in recent:
            act = menu.addAction(f"{Path(p).name}    —    {p}".replace("&", "&&"))
            act.setEnabled(Path(p).is_dir())
            act.setToolTip(p)
            act.triggered.connect(lambda _=False, p=p: self.open_workspace_path(p))
        menu.addSeparator()
        menu.addAction("Clear list", clear_recent)

    # ---- steps being run
    def _on_run_started(self, step: Step):
        dlg = RunLogDialog(step, self.workspace.root, self.runs, self)
        self._logs[step.id] = dlg
        dlg.finished.connect(lambda _=0, sid=step.id: self._logs.pop(sid, None))
        dlg.show()
        self.statusBar().showMessage(f"Step {step.id} started", 5000)

    def _on_run_finished(self, step: Step):
        if step.id in self._logs:
            self._logs[step.id].on_finished(step)
        self.statusBar().showMessage(f"Step {step.id} ({step.label}) finished: {step.status}", 10000)

    def _refresh_runs_button(self):
        n = len(self.runs.running())
        self.runs_btn.setVisible(n > 0)
        self.runs_btn.setText(f"{n} step{'s' if n > 1 else ''} running")

    def _show_runs_menu(self):
        menu = QMenu(self)
        for step in self.runs.running():
            sub = menu.addMenu(f"{step.id}  {step.label}".replace("&", "&&"))
            sub.addAction("Show log", lambda sid=step.id: self._logs[sid].show() if sid in self._logs else None)
            sub.addAction("Cancel step", lambda sid=step.id: self.runs.cancel(sid))
        menu.exec(self.runs_btn.mapToGlobal(self.runs_btn.rect().topLeft()))

    def _on_registry_state(self, ok: bool, message: str):
        if not ok:
            self.statusBar().showMessage(message, 8000)

    # ---- updates (notify, then confirm in the dialog)
    def _background_check(self):
        today = date.today().isoformat()
        if str(settings().value("update/last_check", "")) == today:
            return                                 # at most one automatic check per day
        self._checker = start_check(self)
        self._checker.result.connect(self._on_check)
        self._checker.start()

    def _on_check(self, res: UpdateResult):
        s = settings()
        s.setValue("update/last_check", date.today().isoformat())
        s.sync()
        n = sum(1 for i in res.items if not i.blocked)
        if n:
            self._update_result = res
            self.update_btn.setText(f"{n} update{'s' if n > 1 else ''} available")
            self.update_btn.show()

    def open_updates(self, result: UpdateResult | None = None):
        dlg = UpdateDialog(self, result)
        dlg.exec()
        if dlg.installed_any:
            self.build_tools_menu()
            self.update_btn.hide()
        self._refresh_guide()
        if dlg.restart:
            wheel, version = dlg.restart
            if self.runs.running():
                QMessageBox.information(self, "Update", "The update is downloaded, but steps are running. "
                                        "Check for updates again once they have finished.")
                return
            try:
                schedule_app_update(wheel, version)
            except Exception as e:  # noqa: BLE001
                QMessageBox.critical(self, "Update", f"Cannot start the update:\n{e}")
                return
            self.hide()
            QApplication.instance().quit()

    # ---- ? > Plugins
    def _build_plugins_menu(self, menu: QMenu):
        for text, slot in (("Reload plugins", self.build_tools_menu),
                           ("Open plugins folder", lambda: QDesktopServices.openUrl(
                               QUrl.fromLocalFile(str(plugins_dir())))),
                           ("Create a plugin…", self.create_plugin),
                           ("Order of the menus…", self.order_menus)):
            a = QAction(text, self)
            a.setMenuRole(QAction.MenuRole.NoRole)
            a.triggered.connect(slot)
            menu.addAction(a)
        menu.addSeparator()
        menu.setToolTipsVisible(True)
        self.keep_script_act = QAction("Keep a knit-ready script in each step", self)
        self.keep_script_act.setMenuRole(QAction.MenuRole.NoRole)
        self.keep_script_act.setCheckable(True)
        self.keep_script_act.setChecked(self.runs.keep_script)
        self.keep_script_act.setToolTip(
            "Copy the script of the tool into the step folder, with its parameter file set,\n"
            "to knit it or run it chunk by chunk in RStudio. Applies to the next runs.")
        self.keep_script_act.toggled.connect(self._toggle_keep_script)
        menu.addAction(self.keep_script_act)

    def _toggle_keep_script(self, on: bool):
        self.runs.keep_script = on
        set_keep_script(on)

    def create_plugin(self):
        folder = create_plugin_flow(self)
        if folder is None:
            return
        self.build_tools_menu()
        box = QMessageBox(QMessageBox.Icon.Information, "Create a plugin",
                          f"The plugin was created in:\n{folder}\n\nIt is in its category menu now. "
                          "Edit its files, then use ? > Plugins > Reload plugins.", parent=self)
        open_btn = box.addButton("Open folder", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ---- tools menu
    def build_tools_menu(self):
        """(Re)build one top-level menu per plugin category, placed before the "?" menu."""
        for menu in self.tool_menus:
            self.menuBar().removeAction(menu.menuAction())
            menu.deleteLater()
        self.tool_menus = []
        enabled = self.workspace is not None
        by_category: dict[str, list] = {}
        for m in discover(plugins_dir()):                # tools of a category: by their order, then name
            by_category.setdefault(m.category, []).append(m)
        self.categories = ordered_categories(by_category)  # the menu bar: the order of ? > Plugins > Order…
        for category in self.categories:
            menu = QMenu(category.replace("&", "&&"), self)
            menu.setToolTipsVisible(True)
            menu.setEnabled(enabled)
            self.menuBar().insertMenu(self.help_menu.menuAction(), menu)
            self.tool_menus.append(menu)
            for m in by_category[category]:
                self._add_tool_action(menu, m)

    def _add_tool_action(self, menu: QMenu, m) -> None:
        act = menu.addAction(m.name)
        if m.error:
            act.setEnabled(False)
            act.setToolTip(f"Unavailable: {m.error}")
        else:
            act.setToolTip(m.tooltip)
            act.setStatusTip(m.tooltip)
            act.triggered.connect(lambda _=False, m=m: self.open_tool(m))

    def order_menus(self) -> None:
        """? > Plugins > Order of the menus: drag the categories, then rebuild the menu bar."""
        dlg = CategoryOrderDialog(self.categories, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            set_category_order(dlg.result_order())
            self.build_tools_menu()

    def tool_window_size(self, wanted: QSize) -> QSize:
        """Grow the window to show a whole tool, within the screen: a longer form scrolls."""
        size = self.size().expandedTo(wanted)
        screen = self.screen()
        if screen is not None:
            frame = self.frameGeometry().size() - self.geometry().size()      # title bar and borders
            size = size.boundedTo(screen.availableGeometry().size() - frame)
        return size

    def open_tool(self, m):
        if not self.workspace:
            QMessageBox.information(self, "Workspace", "Open or create a workspace first.")
            return
        try:
            tool = load_tool(m, self.ctx, self)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Plugin error", f"Cannot load '{m.name}':\n{e}")
            return
        old = self.centralWidget()
        around = self.size() - old.size() if old is not None and self.isVisible() else QSize(0, 0)
        self.setCentralWidget(tool)
        self.resize(self.tool_window_size(tool.sizeHint() + around))
        self._tool_name = m.name
        self._refresh_workspace_ui()


def main():
    app = QApplication(sys.argv)
    tooltips.install(app)
    apply_theme(str(settings().value("ui/theme", DEFAULT_THEME)))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
