"""Public plugin API (version 3).

A plugin GUI subclasses ToolPlugin and implements build_ui(), validate() and
collect_parameters(). The core provides the step label and comment, the Help and Run buttons,
the step folder inside the workspace, the JSON parameters (the plugin's own plus the step context),
the R pre-flight check, the process, the console log and the registry updates.

Step context added by the core to the JSON read by the Rmd:
  step_id, label, comment, workspace_dir, step_dir, data_dir, reports_dir, helpers_dir,
  input_step_ids, input_steps, api_version, plugin_id, plugin_version, workspace_options (app 0.17.0: a copy of
  the options of the workspace in the step folder, read with read_workspace_options(cfg) of helpers.R).
Those folders and the parameters declared in [[inputs]] are written with '/' as separator, on every system.
The Rmd writes FCS/RDS to continue the analysis in data_dir and end products (XLSX, text) in
reports_dir, creating them when needed. Plugins no longer choose an output folder.
self.drafts (None without a workspace) keeps copies of a file that the user edits by hand before a step
uses it, in the hidden folder of the workspace and not in a step: see services/drafts.py. A file of a draft
passed as an input parameter is recorded like any input inside the workspace, so Re-run finds it again.
self.workspace_option(name) gives an option of the workspace (Workspace > Workspace options: colour scales, contour
lines, order of the markers; services/wsoptions.py), to show it in the form; the script reads the copy given to
its run. workspace_options_changed() is called when the user saves them while the tool is open.
self.preference(name) gives a preference of the user (? > Preferences, services/preferences.py; none is defined
now), and preferences_changed() is called when they are saved.
`[requires] secrets = ["ANTHROPIC_API_KEY"]` in plugin.toml gives the key of ? > Preferences > AI (or of the
environment) to the R process of the plugin, as an environment variable: read it with Sys.getenv().
Never put it in the parameters, and never print it.
helpers_dir holds the R helpers shared by the scripts: helpers.R (to source) and footer.Rmd (a
child document); see the Rmd contract in CLAUDE.md. Version 3 requires the scripts to use them.
A plugin with `[interactive] app = "<folder>"` in plugin.toml first runs a Shiny app (stage 1) that writes its
decisions to `interactive_result` (also in the JSON), then the script (stage 2): see docs/writing_a_plugin.md.
`[interactive] python = "<file.py>"` runs a Python program with its own window instead of the app, and
`prepare = "<file.R>"` an R script before either (Rscript <file.R> <run_parameters.json>).
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from . import API_VERSION
from .manifest import Manifest
from .services import stepid
from .services.apikeys import SECRETS, find_key
from .services.drafts import Draft, DraftError, Drafts
from .input_ui import InputPicker
from .services import lineage, wsoptions
from .services.preferences import preference
from .services.rinfo import find_rscript
from .services.runmanager import RunError, RunManager
from .services.runner import missing_r_packages
from .services.settings import settings
from .services.workspace import Workspace
from .widgets import HelpDialog

__all__ = ["ToolPlugin", "ToolContext", "API_VERSION", "Draft", "DraftError", "Drafts"]


class ToolContext:
    """What the application gives to a tool: the active workspace and the run manager."""

    def __init__(self, get_workspace, runs: RunManager):
        self._get_workspace, self.runs = get_workspace, runs

    @property
    def workspace(self) -> Workspace | None:
        return self._get_workspace()

    @property
    def registry(self):
        return self.runs.registry


class ToolPlugin(QWidget):
    def __init__(self, manifest: Manifest, ctx: ToolContext | None = None, parent=None):
        super().__init__(parent)
        self.manifest, self.ctx = manifest, ctx
        self._r_checked = False
        self._pickers: dict[str, InputPicker] = {}
        self._rerun_of = ""

        self.intro = QLabel()                  # plugins set the short explanation text
        self.intro.setWordWrap(True)

        self.label_edit = QLineEdit()          # step label and comment: provided for every tool
        self.label_edit.setPlaceholderText(f"optional, default: {manifest.id}")
        self.comment_edit = QLineEdit()
        self.comment_edit.setPlaceholderText("optional")
        self.folder_preview = QLabel()
        self.folder_preview.setStyleSheet("color: gray")
        self.label_edit.textChanged.connect(self._update_preview)
        self._update_preview()
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFrameShadow(QFrame.Shadow.Sunken)

        self.form = QFormLayout()              # the step strip first, then the plugin's own rows
        self.form.addRow("Step label:", self.label_edit)
        self.form.addRow("Comment:", self.comment_edit)
        self.form.addRow("", self.folder_preview)
        self.form.addRow(rule)
        self.help_btn = QPushButton("Help")
        self.run_btn = QPushButton("Run")
        self.run_btn.setDefault(True)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.help_btn)
        row.addWidget(self.run_btn)
        # the intro and the form scroll when the window is too short for them (else Qt squeezes the rows on top of
        # each other); Help and Run stay visible below
        self._content = QWidget()
        inner = QVBoxLayout(self._content)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self.intro)
        inner.addLayout(self.form, 1)        # the spare height goes to the form: its rows stay at the top, and an
                                             # expanding field (a table) grows
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidget(self._content)
        lay = QVBoxLayout(self)
        lay.addWidget(self.scroll_area, 1)
        lay.addLayout(row)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)       # wheel over a drop-down: scroll the form (removed with the tool)

        self.help_btn.clicked.connect(self._show_help)
        self.run_btn.clicked.connect(self._run)
        self.build_ui()

    # ---- to implement in plugins
    def build_ui(self) -> None:
        raise NotImplementedError

    def validate(self) -> str | None:
        """Return an error message, or None if parameters are valid."""
        return None

    def collect_parameters(self) -> dict:
        """Return the JSON-serialisable parameters of the tool (not the step context)."""
        raise NotImplementedError

    def apply_parameters(self, params: dict) -> list[str]:
        """Fill the form from saved parameters (the inverse of collect_parameters). Return warnings for
        values that cannot be restored. Needed for re-run; unknown keys must be ignored, missing ones
        left at their defaults."""
        raise NotImplementedError

    # ---- provided by the core
    def setting(self, key: str, default=""):
        """Read a value remembered for this plugin (stored in the INI file)."""
        return settings().value(f"plugins/{self.manifest.id}/{key}", default)

    def set_setting(self, key: str, value) -> None:
        s = settings()
        s.setValue(f"plugins/{self.manifest.id}/{key}", value)
        s.sync()

    def preference(self, name: str) -> str:
        """A preference of the user, such as 'mfi_color_scale' (see services/preferences.py)."""
        return preference(name)

    def preferences_changed(self) -> None:
        """Called when the preferences are saved while the tool is open: refresh what shows them.
        Does nothing by default."""

    def workspace_option(self, name: str):
        """The current value of an option of the workspace, such as 'mfi_color_scale' (see
        services/wsoptions.py); its default when no workspace is open. A run gets them all in a copy:
        cfg$workspace_options, read with read_workspace_options(cfg) in the script."""
        return wsoptions.option(self.ctx.workspace if self.ctx else None, name)

    def workspace_options_changed(self) -> None:
        """Called when the options of the workspace are saved while the tool is open: refresh what shows
        them. Does nothing by default."""

    def input_picker(self, param: str, filter_: str = "All files (*)", start_dir=None) -> InputPicker:
        """File field for an input declared in plugin.toml ([[inputs]]): shows where the file comes from,
        offers 'From step…' for lineage inputs, accepts drag and drop."""
        spec = next((i for i in self.manifest.inputs if i.param == param), None)
        if spec is None:
            raise ValueError(f"'{param}' is not declared in [[inputs]] of plugin.toml")
        picker = InputPicker(self.ctx, spec, filter_, start_dir, self)
        self._pickers[param] = picker
        return picker

    @property
    def drafts(self) -> Drafts | None:
        """The drafts of this plugin in the active workspace: copies of a file that the user edits by
        hand before a step uses it, kept outside the steps. None when no workspace is open."""
        ws = self.ctx.workspace if self.ctx else None
        return Drafts(ws, self.manifest.id) if ws else None

    # ---- column names remembered in the workspace, shared by the plugins
    def remembered_column(self, role: str) -> str:
        """The column chosen for `role` ('batch', 'condition', 'count', ...) in the last step run in this
        workspace by any plugin; '' when none (or no workspace)."""
        ws = self.ctx.workspace if self.ctx else None
        return ws.remembered(f"columns/{role}") if ws else ""

    def remember_column(self, role: str, name: str) -> None:
        """Remember the column chosen for `role`, to propose it again in this workspace. An empty name is
        ignored. Call it from `remember_choices`."""
        ws = self.ctx.workspace if self.ctx else None
        if ws and name and name.strip():
            ws.remember(f"columns/{role}", name.strip())

    def propose_column(self, combo, role: str, default: str) -> None:
        """Put the column remembered for `role` in a `ColumnCombo` that still holds `default`, when the list
        has it (or there is no list). Call it at the end of `build_ui` and after the table is loaded."""
        proposed = getattr(combo, "_proposed", "")
        if proposed and combo.text() == proposed and combo.table is not None and proposed not in combo.columns():
            combo.setText(default)                  # proposed before the table was known, and this one lacks it
            combo._proposed = ""
        name = self.remembered_column(role)
        if not name or combo.text() != default or name == default:
            return
        if combo.table is not None and name not in combo.columns():
            return
        combo.setText(name)
        combo._proposed = name

    def remember_choices(self) -> None:
        """Called once a step has started: remember what should be proposed again (see `remember_column`).
        Does nothing by default."""

    @property
    def supports_rerun(self) -> bool:
        return type(self).apply_parameters is not ToolPlugin.apply_parameters

    def rerun(self, step) -> list[str]:
        """Prefill the tool from a previous step. Inputs inside the workspace are re-resolved from their
        relative path; external inputs are checked against their recorded size and date."""
        params, warns = dict(step.params), []
        ws = self.ctx.workspace
        for f in step.input_files:
            name = f.get("param")
            if f.get("inside") and f.get("rel") and ws:
                params[name] = str(ws.root / f["rel"])
            path = Path(params.get(name) or "")
            if not path.exists():
                warns.append(f"{name}: file not found ({path})")
            elif f.get("size") is not None and path.is_file():
                st = path.stat()
                when = datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if st.st_size != f["size"] or when != f.get("mtime"):
                    warns.append(f"{name}: the file changed since step {step.id}")
        warns += self.apply_parameters(params)
        if step.plugin_version and step.plugin_version != self.manifest.version:
            warns.append(f"Step {step.id} used plugin version {step.plugin_version}, "
                         f"this is {self.manifest.version}: check the parameters")
        self.label_edit.setText("" if step.label == step.plugin else step.label)
        self.comment_edit.setText(step.comment)
        self._rerun_of = step.id
        return warns

    def use_step_as_input(self, step_id: str) -> bool:
        """Fill the first lineage input with a file of the given step (asks which one)."""
        for spec in self.manifest.inputs:
            if spec.lineage and spec.param in self._pickers:
                return self._pickers[spec.param].choose_from_step(step_id)
        return False

    def _input_warnings(self) -> list[str]:
        out = []
        for param, picker in self._pickers.items():
            ref = picker.ref()
            if ref:
                level, text = lineage.describe(ref, self.ctx.registry)
                if level == "warn":
                    out.append(f"{param}: {text}")
        return out

    def sizeHint(self) -> QSize:
        """The whole form without scrolling, plus the buttons (a scroll area alone hints a small size)."""
        lay = self.layout()
        m = lay.contentsMargins()
        content = self._content.sizeHint()
        buttons = lay.itemAt(1).sizeHint()
        bar = self.scroll_area.verticalScrollBar().sizeHint().width()
        return QSize(max(content.width() + bar, buttons.width()) + m.left() + m.right(),
                     content.height() + lay.spacing() + buttons.height() + m.top() + m.bottom())

    def eventFilter(self, obj, event) -> bool:
        """A drop-down or spin box of the form takes the wheel only once clicked: before, the wheel scrolls the
        form, so scrolling past a table of drop-downs does not change them."""
        kind = event.type()
        if kind in (QEvent.Type.Polish, QEvent.Type.Wheel) and isinstance(obj, (QComboBox, QAbstractSpinBox)) \
                and self._content.isAncestorOf(obj):
            if kind == QEvent.Type.Polish:
                obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)       # else the wheel gives them the focus
            elif not obj.hasFocus():
                QApplication.sendEvent(self.scroll_area.viewport(), event)
                return True
        return super().eventFilter(obj, event)

    def _update_preview(self):
        name = stepid.sanitize_label(self.label_edit.text(), self.manifest.id)
        self.folder_preview.setText(f"Step folder: <id>_{name}")

    def _show_help(self):
        f = self.manifest.dir / self.manifest.help if self.manifest.help else None
        html = f.read_text(encoding="utf-8") if f and f.is_file() else f"<p>{self.manifest.tooltip}</p>"
        HelpDialog(html, self).exec()

    def _warn(self, title: str, text: str):
        QMessageBox.warning(self, title, text)

    def _run(self):
        if (err := self.validate()):
            return self._warn("Missing parameter", err)
        ws = self.ctx.workspace if self.ctx else None
        if ws is None:
            return self._warn("Workspace", "Open or create a workspace first (Workspace menu).")
        if ws.read_only:
            return self._warn("Workspace", "This workspace is open read-only: steps cannot be run.")
        rscript = find_rscript()
        if not rscript:
            return self._warn("R not found", "Open ? > Check setup… to detect or install R.")
        m = self.manifest
        if (absent := [SECRETS[n] for n in m.requires_secrets if not find_key(n)[0]]):
            return self._warn("API key", f"This tool needs a {', '.join(absent)}: set it in ? > Preferences > AI.")
        if not self._r_checked and (m.requires_r or m.requires_bioc):
            try:
                missing = missing_r_packages(rscript, m.r_specs())
            except Exception as e:  # noqa: BLE001
                return self._warn("R error", f"Cannot query R packages:\n{e}")
            if missing:
                need = [f"{n} (version {m.r_min[n]} or later)" if n in m.r_min else n for n in missing]
                return self._warn("Missing R packages", "Missing or too old: " + ", ".join(need) +
                                  "\n\nOpen ? > Check setup… to install them.")
            self._r_checked = True

        warns = self._input_warnings()
        if warns and QMessageBox.question(
                self, "Input warning", "\n".join(warns) + "\n\nRun anyway?") != QMessageBox.StandardButton.Yes:
            return
        try:
            self.ctx.runs.start(rscript, m, self.collect_parameters(),
                                self.label_edit.text(), self.comment_edit.text(), self._rerun_of)
        except RunError as e:
            return self._warn("Cannot start the step", str(e))
        self._rerun_of = ""
        self.remember_choices()
        self.run_btn.setEnabled(False)         # avoid an accidental double click: runs are concurrent
        QTimer.singleShot(1500, lambda: self.run_btn.setEnabled(True))
