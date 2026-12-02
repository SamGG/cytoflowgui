# Releasing updates

How a change reaches the users. Run every command from `cytoflow/` (the folder that holds the three
repositories). Use `git -C <repo>`; the root is not a repository.

Two indexes drive the updates, and the order of the steps matters: **upload the files first, publish
the index last**, because the index is what the users read.

| What | Index | Where it lives | Files |
|---|---|---|---|
| Plugins | `index.json` | `main` of `cytoflowplugins` (raw) | zips in the `plugins` release of `cytoflowplugins` |
| The app | `app-index.json` | the latest release of `cytoflowgui` (`releases/latest/download/`) | wheel, installer, R ZIP in that release |

## A. A plugin changes (the common case)

1. Edit `cytoflowplugins/plugins/<id>/`. Bump `version` in its `plugin.toml`.
2. If it needs a newer `cytoElements`, put `"cytoElements>=x.y.z"` in `[requires] r`. If it needs a new
   core feature, raise `requires.app`.
3. Commit in `cytoflowplugins`.
4. Build the zips and the index:

   ```powershell
   cd cytoflowplugins
   ..\cytoflowgui\.venv\Scripts\python.exe tools\make_index.py `
     --base-url https://github.com/SamGG/cytoflowplugins/releases/download/plugins `
     --r-packages r_packages.json
   ```

   It refuses a plugin minimum above the `cytoElements` version published in `r_packages.json`.
   Check `git diff index.json`: only the plugins you meant to release should change.
5. Upload the new zip(s) from `dist/` (the `--dist` folder) to the `plugins` release:

   ```powershell
   gh release upload plugins dist\<id>-<version>.zip --repo SamGG/cytoflowplugins
   ```
6. Commit and push `index.json` (and `r_packages.json` if it changed) to `main`.
7. Users see the update the next time the app checks the index (Update dialog).

A plugin with `user = true` is never published, and `make_index.py` refuses it.

## B. `cytoElements` changes

1. Bump `Version` in `DESCRIPTION`. Run `devtools::document('cytoElements')` and
   `devtools::test('cytoElements')`. Commit and push.
2. Tag a release and push the tag (never point at `main`):

   ```powershell
   git -C cytoElements tag vX.Y.Z
   git -C cytoElements push origin vX.Y.Z
   ```
3. In `cytoflowplugins/r_packages.json` set the new `tag` and `version`.
4. Bump the plugins that need the new package, with the new minimum (recipe A).
5. Rebuild the R ZIP (recipe C, step 6) and attach it to the app release, so that a new user gets the new
   package from the ZIP. A user who already has R gets it from the tag at the end of a plugin update.
6. The R ZIP build installs from a clean R, so it catches a missing dependency declaration (an import in
   `NAMESPACE` that is not in `DESCRIPTION`).

## C. The app itself

1. Set the same version in `cytoflowgui/cytoflowgui/__init__.py` and `cytoflowgui/pyproject.toml`.
   Bump `API_VERSION` only for a breaking plugin-contract change.
2. Run the tests (`cytoflowgui\.venv\Scripts\pytest.exe cytoflowgui\tests`) and commit.
3. Build the wheel from a clean export of `HEAD` (see `CLAUDE.md`), into `cytoflowgui\dist`.
4. Write the app index:

   ```powershell
   cytoflowgui\.venv\Scripts\python.exe cytoflowgui\tools\make_app_index.py `
     cytoflowgui\dist\<wheel> `
     --base-url https://github.com/SamGG/cytoflowgui/releases/download/v<version>
   ```
5. Build the installer: `powershell -File cytoflowgui\installer\build_installer.ps1`
   (needs `winget install JRSoftware.InnoSetup`).
6. Rebuild the R ZIP with `powershell -File cytoflowgui\installer\build_r_zip.ps1` when the `cytoElements`
   tag or a plugin's R requirements changed. Otherwise reuse the previous ZIP, but **attach it to every
   app release**: the "Download R..." button of the setup wizard opens `releases/latest`.
7. Tag and push:

   ```powershell
   git -C cytoflowgui tag v<version>
   git -C cytoflowgui push origin main v<version>
   ```
8. Create the release with all the files:

   ```powershell
   gh release create v<version> `
     cytoflowgui\dist\<wheel> cytoflowgui\dist\app-index.json `
     cytoflowgui\dist\cytoflowgui-<version>-setup.exe `
     cytoflowgui\dist\cytoflowgui-R-<R version>-win-x64.zip `
     --repo SamGG/cytoflowgui --title "v<version>"
   ```

   Check the path where `make_app_index.py` wrote `app-index.json`.
9. Installed apps read `app-index.json` from the latest release, download the wheel (SHA-256 checked) and
   run `python -m pip install --upgrade <wheel>` through `apply_update.py`, after the app exits.

## Checks before announcing

- `index.json` and `app-index.json` open in a browser at their public URLs and list the new version.
- Every file named in an index downloads (HTTP 200) and its SHA-256 matches.
- The previous release is not deleted: installed apps may still use its URLs.

## Known limits

- The installer is unsigned: Windows SmartScreen warns on first run.
- The in-app update of the app itself (installed 0.12.0 -> later version) has not been exercised on a
  real installation. Test it with a throwaway release before relying on it.
