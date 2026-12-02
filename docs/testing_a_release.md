# Testing a release as a new user

How to install the current release from scratch and check it works, the way a user would.

## Where to test

- **Best**: a clean Windows environment (Windows Sandbox, a virtual machine, or a spare Windows account),
  so that nothing of the development setup is visible.
- **On the development machine**: possible, but the development R, the user data folder and the plugins
  folder can hide problems. Follow "Prepare" below.

## Prepare (development machine only)

Rename these folders (do not delete them), so that the test starts from nothing:

- `%LOCALAPPDATA%\cytoflowgui` (settings, plugins, cache).
- `%LOCALAPPDATA%\Programs\cytoflowgui` and `%LOCALAPPDATA%\Programs\R`, if they exist.

Then check that the app cannot find another R:

- `RSCRIPT_PATH` must not be set (the IDE terminal sets it: start the app from the Start menu).
- No R in `PATH`, and none installed through the Windows registry (Settings > Apps). If one is, the
  "R not found" screen will not appear and the test is not a fresh start.
- `CYTOFLOW_PLUGINS_DIR` must not be set.

## Steps

1. **Install the app.** Download `cytoflowgui-<version>-setup.exe` from
   https://github.com/SamGG/cytoflowgui/releases/latest and run it. It installs per user, with no
   administrator rights. SmartScreen warns because the installer is unsigned: More info > Run anyway.
2. **Start the app** from the Start menu shortcut. With no R, the setup wizard opens and the R row is red.
3. **Get R.** Click *Download R...* (it opens the release page). Download
   `cytoflowgui-R-<R version>-win-x64.zip` (about 350 MB).
4. **Unzip it** into `%LOCALAPPDATA%\Programs\R`, so that
   `%LOCALAPPDATA%\Programs\R\R-<R version>\bin\x64\Rscript.exe` exists.
5. **Click Re-check.** R, the R packages and Pandoc should be green. Nothing should need installing: the
   ZIP holds the packages. (If the packages row is red, `cytoElements` or a dependency is missing from
   the ZIP: that is a release bug.)
6. **Install the plugins.** A fresh install has an empty plugins folder. Open the Update dialog and
   install the plugins from the index. Restart if asked.
7. **Create a workspace** (an empty folder) and run a small plugin on non-sensitive test data. Check:
   - the step appears in the Steps dock with status `ok`;
   - the report opens, and `console.log` shows no error;
   - the step folder holds `step.json`, `run_parameters.json`, `data/` and `reports/`.
8. **Test an interactive plugin** (`flowbunch_transform`): the browser opens, the answer is applied, the
   step ends `ok`.
9. **Close and reopen** the app: the workspace, the steps and the plugins are still there.

## Testing an update

A real update needs a version newer than the installed one:

1. Install version N (steps 1-6).
2. Publish version N+1 as a **throwaway**: bump the version, build the wheel and `app-index.json`, create
   a pre-release or a separate test repository, and point the app to it with `CYTOFLOW_APP_INDEX`
   (or the INI key `update/*`). Do not release a throwaway on `releases/latest`.
3. In the installed app, open the Update dialog, accept the update and let the app restart.
4. Check the new version in the About box and that the workspace still opens.
5. Same for a plugin: bump a plugin, publish it with `make_index.py` to a test location
   (`CYTOFLOW_PLUGINS_INDEX`), update from the dialog, check the new version loads.

## Restore (development machine)

1. Uninstall the app (Settings > Apps) and delete the folders created by the test.
2. Rename your original folders back.

## What to record when something fails

- The log in `%LOCALAPPDATA%\cytoflowgui\logs\` and the `console.log` of the failed step.
- The step of this page where it failed, the R version shown by the wizard, and the app version.
- Do not attach data files or workspace folders.
