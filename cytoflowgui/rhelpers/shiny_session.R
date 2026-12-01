# shiny_session.R -- bootstrap and helpers of the interactive plugins, shipped with
# cytoflowgui. A plugin that declares `[interactive] app = "app"` in plugin.toml
# has a Shiny app in that folder (app.R). The core starts it like this:
#
#   Rscript -e "source(<this file>); cytoflow_run_app(<app dir>, <params file>)"
#
# `run_parameters.json` is the same file as for the script.Rmd of the plugin, and
# holds `interactive_result`: where the app writes its answer.
#
# Contract of the app (app.R):
#   * protect the page with cytoflow_protect_ui(ui);
#   * read the parameters with cytoflow_cfg();
#   * end with cytoflow_finish(result)  (the user applied) or
#     cytoflow_finish(status = "cancelled"). Do not stop the app when a browser
#     session ends: a reload of the page ends a session.
#   * write nothing else: the data and the report are made by script.Rmd, which
#     reads the answer in cfg$interactive_result (the `result` of the file).
#
# Idea, not built: copy/paste of the decisions. The answer is plain JSON on
# purpose, so that a later version can copy `result` as text from one step and
# paste it into another step or another flowBunch.

.cfs <- new.env(parent = emptyenv())

# progress line, streamed into the GUI log (stderr); same as log_msg of helpers.R
.cfs_log <- function(...) {
  cat(sprintf("[INFO] %s\n", sprintf(...)), file = stderr())
}

# Run the app of a plugin on a free port of this computer only, and say where it
# is with a line the core reads: CYTOFLOW_READY <url>
cytoflow_run_app <- function(app_dir, params_file) {
  .cfs$cfg <- jsonlite::read_json(params_file, simplifyVector = TRUE)
  if (is.null(.cfs$cfg$interactive_result)) {
    stop("interactive_result is missing in ", params_file, call. = FALSE)
  }
  # a guard against a casual visit, not a security boundary
  .cfs$token <- paste(sample(c(letters, LETTERS, 0:9), 24, replace = TRUE),
                      collapse = "")
  # shiny calls this function when the server is listening
  announce <- function(url) {
    cat(sprintf("CYTOFLOW_READY %s/?token=%s\n", sub("/+$", "", url), .cfs$token),
        file = stderr())
  }
  shiny::runApp(
    normalizePath(app_dir, winslash = "/"),
    host = "127.0.0.1", port = httpuv::randomPort(),
    launch.browser = announce, quiet = TRUE
  )
  .cfs_log("The editor is closed")
  invisible(NULL)
}

# the parameters of the step (what script.Rmd reads as cfg)
cytoflow_cfg <- function() {
  if (is.null(.cfs$cfg)) stop("Not started by cytoflowgui.", call. = FALSE)
  .cfs$cfg
}

# The UI of the app, answering only to the address given to the browser
cytoflow_protect_ui <- function(ui) {
  function(req) {
    query <- shiny::parseQueryString(req$QUERY_STRING)
    if (!identical(query$token, .cfs$token)) {
      return(shiny::httpResponse(403L, "text/plain", "Forbidden"))
    }
    if (is.function(ui)) ui(req) else ui
  }
}

# Write the answer, then stop the app. `result` is any list that jsonlite can
# write; script.Rmd reads it back. status "cancelled": nothing is applied.
cytoflow_finish <- function(result = list(), status = c("applied", "cancelled")) {
  status <- match.arg(status)
  path <- cytoflow_cfg()$interactive_result
  answer <- list(
    status = status, result = result,
    finished_at = format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
  )
  tmp <- paste0(path, ".tmp")
  # na = "null": a missing value is written, so that a column of a table that
  # is all NA is still there when script.Rmd reads the answer
  jsonlite::write_json(answer, tmp, auto_unbox = TRUE, null = "null", na = "null",
                       pretty = TRUE, digits = NA)
  if (file.exists(path)) file.remove(path)
  if (!file.rename(tmp, path)) stop("Cannot write ", path, call. = FALSE)
  .cfs_log("Answer written (%s)", status)
  shiny::stopApp()
  invisible(path)
}

# Stop the step with an error: the message goes to the log, R exits with 1, the
# step is `failed`. For what the app cannot go on without (for instance a
# flowBunch that cannot be opened). Use cytoflow_finish(status = "cancelled")
# when the user gives up.
cytoflow_fail <- function(message) {
  cat(sprintf("Error: %s\n", message), file = stderr())
  quit(save = "no", status = 1L)
}
