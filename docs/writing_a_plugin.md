# Writing a plugin

A plugin is a folder with four files: a small Qt form (`gui.py`) that collects parameters, and an
RMarkdown script (`script.Rmd`) that the application renders with R. The application owns everything
else: the step label and comment, the Help and Run buttons, the step folder, the R process, the log.

## Quick start

1. Choose **? > Plugins > Create a plugin…** and answer: name, id, category, description, and the kind of
   input (none, one FCS file, a folder of FCS files, an RDS file, a table).
2. The plugin is written to the plugins folder and appears in the menu of its category. It already runs: it
   has an example text and an example option.
3. Edit its files, then use **? > Plugins > Reload plugins**. Reload the tool from its category menu to see form changes.

The plugins folder is shown in Preferences. When running from source, `CYTOFLOW_PLUGINS_DIR` sets it.

## The four files

### plugin.toml

Required: `id, name, category, tooltip, version, api_version, entry, rmd`. `api_version` must equal the
API of the application (the template fills it in). Optional: `help`, `order`, `[requires]`, `[[inputs]]`.

- `order` (whole number) is the place of the tool in the menu of its category: lowest first, same number
  sorted by name, no `order` after the numbered ones. Older applications ignore it.

- `[requires] app` is the minimum application version. `r` lists the CRAN packages the script uses,
  `bioc` the Bioconductor ones. List every package: the application checks them before the first run.
  Each plugin keeps its own list. An entry can ask for a minimum version: `r = ["cytoElements>=0.3.0"]`;
  an installed package that is older counts as missing. A package that is not on CRAN (`cytoElements`) is
  installed from its GitHub release tag, which the plugins `index.json` publishes in `r_packages` (see
  `cytoflowplugins/r_packages.json`); it is installed in the setup wizard and after a plugin update, only
  when a plugin's minimum is not met. Ask for the minimum your script needs, and release the tag before
  the plugin: `make_index.py` refuses a minimum that the published tag does not reach.
- Each file or folder the user picks is declared in `[[inputs]]` (`param`, `kind` = fcs | rds | table |
  flowbunch | any, `folder`, `lineage`, `label`). With `lineage = true` the field offers **From step…** and the
  application records which step produced the file.
- `kind = "flowbunch"` (app 0.16.0) is the folder of a flowBunch made by a step (always a folder; use it with
  `lineage = true`): the field has no **Browse…** button, and **From step…** lists only the folders that hold a
  flowBunch. A flowBunch from outside the workspace can still be dropped on the field (it is shown as external).
- `user = true` marks a plugin created in the application: updates never replace it.

### gui.py

A class derived from `ToolPlugin` (import it from `cytoflowgui.api`):

| Method | Role |
|---|---|
| `build_ui()` | add rows to `self.form`, set `self.intro` |
| `validate()` | return an error message, or `None` |
| `collect_parameters()` | the parameters as a JSON-serialisable dict |
| `apply_parameters(p)` | the inverse: fills the form, returns warnings; this enables **Re-run** |

File fields come from `self.input_picker("<param>")`, for a `param` declared in `[[inputs]]`.
The intro and the form sit in a scroll area (Help and Run stay visible below it), so a long form needs no special
care: give a table a small minimum height and an `Expanding` size policy, and it takes the spare height of a tall
window. A drop-down or spin box of the form takes the mouse wheel only once clicked; before, the wheel scrolls the
form.
The options of the workspace (**Workspace > Workspace options…**, listed in `services/wsoptions.py`: colour scales
`mfi_color_scale`, `mfi_color_scaling`, `freq_color_scale`, `freq_color_scaling`, `density_color_scale`,
`marker_color_scale`, the flag `density_contours` and the list `markers_order`) are given to every run: the core
writes a copy in the step folder, `cfg$workspace_options`, and the script reads it with
`opts <- read_workspace_options(cfg)` (every option, with its default when missing). Do not put them in the
parameters. To show them in the form, read `self.workspace_option(name)` and refresh it in
`workspace_options_changed()` (app 0.16.0).
A plugin that calls the Claude API asks for the key in `plugin.toml`: `secrets = ["ANTHROPIC_API_KEY"]` under
`[requires]` (with `app = "0.13.0"`). The key saved in **? > Preferences > AI**, or else the environment variable,
is set for the R process of that plugin: read it with `Sys.getenv("ANTHROPIC_API_KEY")`. Run is refused without
a key. It is masked in the log, but not in the report: never print it, and do not add it to the parameters.

`self.setting(key)` and `self.set_setting(key, value)` remember a value per plugin. Reusable widgets are in
`cytoflowgui.widgets`.

**Columns of the metadata.** `services/metatable.read_table(xlsx, "pheno")` reads a sheet. `ColumnCombo` (one
column, editable: a name can be typed) and `ColumnSelector` (a list) offer its columns; both take `exclude=("PAR",)`
(names not offered) and `include_regex="^cell"` (only the names it finds, ignoring case), and `ColumnCombo` takes
`numeric_only` and `allow_empty`. `ColumnListEdit` takes several names, typed with completion or ticked in a
dialog (`selected()`, `set_selected()`). To propose again the columns that the user chose in this workspace, whichever the
plugin: call `self.propose_column(combo, "batch", "batch")` (role, default) at the end of `build_ui` and after the
table is loaded, and implement `remember_choices()` with `self.remember_column("batch", combo.text())`: the core calls
it once a step has started. The roles in use are `batch`, `condition` and `count`; the memory is
`.cytoflow/memory.json` of the workspace. Needs the app 0.13.0.

### script.Rmd

The YAML `params:` has exactly `params_file: ""`. The first chunk reads the parameters and loads the shared
helpers:

```r
cfg <- jsonlite::read_json(params$params_file, simplifyVector = TRUE)
source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)
```

`cfg` holds your parameters plus the step context: `step_id`, `label`, `comment`, `step_dir`, `data_dir`,
`reports_dir`, `workspace_dir`, `helpers_dir`, `input_steps`, `plugin_id`, `plugin_version`. The folders and
the parameters declared in `[[inputs]]` are paths written with `/` on every system, so they can be stored or
shown as they are. Paths that R builds itself (`normalizePath()`, `list.files()`) should be written with `/`
too: `normalizePath(x, winslash = "/")`.

- Write data that later steps continue from (FCS, RDS) to `cfg$data_dir`, and end products (XLSX, text) to
  `cfg$reports_dir`. Create the folder first. Build paths with `file.path()`; never hardcode them.
- Shared helpers: `log_msg()` (a progress line in the application log), `with_log()` (sends messages and
  warnings of a call to the log), `note()` / `print_notes()`, `is_text()`, `is_flag()`, `as_chr()`,
  `safe_name()`, `list_fcs_files()`, `write_session_info()`, `step_info()` (summary table) and
  `report_only_from_here()` (call it once the results are saved: later chunk errors stay in the report
  instead of failing the step).
- End the script with the shared footer, a chunk with
  `child = file.path(cfg$helpers_dir, "footer.Rmd")`.

### help.html

The text of the Help button: what each field means, and what the step writes.

## Running and debugging

Each run creates a step folder in the workspace with `run_parameters.json`, `console.log` (everything the
script wrote), `<id>_report.html`.

To debug step by step in RStudio, tick **? > Plugins > Keep a knit-ready script in each step**, then run the
tool. The step folder then also holds `<id>.Rmd`: a copy of the script whose `params_file` is already the
`run_parameters.json` of that step. Open it in RStudio and knit it, or run the chunks one by one. The option
is remembered and applies to the next runs; the copy has the same line numbers as the plugin script, so an
error line can be looked up in either.

Without the option, open the plugin's `script.Rmd`, set the working folder to the step folder, and run in the
console `params <- list(params_file = "run_parameters.json")`. Then run the chunks in order.

## Drafts: a file the user edits by hand

A step never modifies the output of another step. When the user must edit a file before a step uses it (the
metadata of a flowBunch, a mapping table), the plugin keeps a copy of it in a **draft**, in the hidden folder of
the workspace, not in a step. `self.drafts` is `None` without a workspace, else:

```python
key = Drafts.source_key(step_id, folder)           # the step that produced the original, else the folder name
draft = self.drafts.create(key, "draft1", original_file, step_id)   # copy; raises DraftError (name, read-only, ...)
self.drafts.list(key)                              # [Draft], several per origin
self.drafts.restart(draft)                         # copy the original again, the edited copy goes to backup/
self.drafts.delete(draft)
self.drafts.source_changed(draft)                  # the original changed since the copy
self.drafts.users(draft, self.ctx.registry)        # ids of the steps that used it
```

`draft.path` is the copy to open (for instance with `QDesktopServices.openUrl`). Pass it to the script as an
ordinary input declared in `[[inputs]]` (`lineage = false`): it is recorded as an input inside the workspace, so
Re-run finds it again. `flowbunch_validate` is a complete example (drop-down of drafts, New draft, Open,
Restart, Delete).

## Interactive plugins (a Shiny app)

Most plugins only collect parameters, then run the script. A plugin that needs the user to look at the
content of the FCS files (for instance to adjust the transformation of each channel) can add a Shiny app
that runs **before** the script, in the same step. Declare it in `plugin.toml`:

```toml
[interactive]
app = "app"          # folder of the plugin holding app.R (shiny is added to the required R packages)
```

The step has two stages, shown in the Steps panel:

1. **interactive**: the core starts the app (`shiny::runApp`, this computer only, a free port), opens it in the
   default web browser, and keeps the **Open editor** button of the Steps panel for later. The app only collects
   decisions. When the user applies them, it writes `interactive_result.json` in the step folder and stops.
2. **render**: the usual `script.Rmd`, with the usual contract. It reads the decisions in
   `cfg$interactive_result` (the `result` member), writes the data and the report. It never depends on a browser,
   so the decisions are the only thing that has to be kept to repeat the step.

How a step ends: the answer says `applied` and R exits with 0: the render stage runs, and its exit code gives
the status. The answer says `cancelled`, or there is none (the app stopped by itself, **Cancel step**): status
`cancelled`, nothing is rendered. R exits with an error, or the app does not say it listens within 60 seconds:
status `failed`.

In `app.R`, use the helpers that the core provides (`rhelpers/shiny_session.R`, already loaded):

```r
ui <- cytoflow_protect_ui(shiny::fluidPage(...))      # answers only to the address given to the browser
server <- function(input, output, session) {
  cfg <- cytoflow_cfg()                               # run_parameters.json, as script.Rmd reads it
  # ... read cfg$flowbunch_dir and show it ...
  shiny::observeEvent(input$apply, cytoflow_finish(list(cofactors = ...)))
  shiny::observeEvent(input$cancel, cytoflow_finish(status = "cancelled"))
}
shiny::shinyApp(ui, server)
```

`cytoflow_fail("message")` stops the step with an error (status `failed`, the message in the log) when the app
cannot go on, for instance when its data cannot be opened. `flowbunch_transform` is a complete example.

Rules: keep the app read-only (the script makes every output); do not stop the app when a browser session
ends, since a reload of the page ends a session; write the result as plain JSON. A form (`gui.py`) is still
needed: it collects what the app needs (which flowBunch, how many cells to show). Idea, not built: copy the
`result` of a step as text and paste it into another step or another flowBunch.

## Interactive plugins (a Python program), with a preparation

The editor can also be a Python program with its own window, run with the Python of the application (which
has PySide6, numpy and pyqtgraph). An optional R script can prepare its data first:

```toml
[interactive]
prepare = "prepare.R"    # optional: Rscript prepare.R <run_parameters.json>
python = "launch.py"     # instead of app: python -I -X utf8 launch.py <run_parameters.json>
```

The step then has up to three stages: **prepare** (R; an error stops the step as `failed`), **interactive**
(the program; no time limit, no browser), **render** (`script.Rmd`). The program writes its answer to
`cfg$interactive_result` as a JSON object whose `status` is `applied` or `cancelled`, and may write other
files next to it; the outcome rules are the ones of a Shiny app. Large data for the editor goes to a folder of
the step (`cfg$step_dir`), and the script deletes it once the outputs are written.

The program runs isolated (`-I`): it imports only the standard library, the packages of the application, and
what it puts on `sys.path` itself. A package published apart is carried in the plugin folder as a copy of a
pinned version: list it in `python_packages.json` (`{"name": {"github", "ref", "path"}}`) and run
`tools/vendor_python.py plugins/<id>` in the plugins repository (`--check` tells whether the copy is the pinned
one). Never edit the copy. `flowbunch_refine_clusters` is a complete example (with `cluster_refine`).

## Publishing

A plugin you want to share goes to the plugins repository (`plugins/<id>/`). Before that, remove
`user = true`, set the version, and make sure `[requires]` is complete. `tools/make_index.py` packs the
plugins and refuses a plugin that still has `user = true`.
