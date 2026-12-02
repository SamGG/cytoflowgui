<#
.SYNOPSIS
  Builds the Windows installer of cytoflowgui: the embeddable Python, the application wheel and its
  dependencies installed in it, packed by Inno Setup (per-user install, no administrator rights).

.DESCRIPTION
  1. downloads the embeddable Python (once, kept in installer\cache, checked against a SHA-256),
  2. installs the wheel and pip in it with "pip --python" (so the wheels match that Python),
  3. checks that the application starts in it,
  4. compiles installer\cytoflowgui.iss -> dist\cytoflowgui-<version>-setup.exe.

  Build the wheel first, from a clean export of the commit to release:
    git archive HEAD | tar -x -C <empty folder>; cd <folder>; python -m build --wheel --outdir <cytoflowgui>\dist .

.EXAMPLE
  powershell -File cytoflowgui\installer\build_installer.ps1
  powershell -File cytoflowgui\installer\build_installer.ps1 -Wheel cytoflowgui\dist\cytoflowgui-0.12.0-py3-none-any.whl
#>
param(
    [string]$Wheel = "",
    [string]$PythonVersion = "3.15.2",
    # SHA-256 of python-<version>-embed-amd64.zip, recorded when this version was first downloaded;
    # change it together with -PythonVersion (the script prints the value it found on a mismatch)
    [string]$PythonSha256 = "d012f3aa29cf07436dae8aea1fec0fd195c2612a0b059b1f915ae0afb9ad1f62",
    [string]$HostPython = "",
    [string]$Iscc = ""
)
$ErrorActionPreference = "Stop"

$repo = Split-Path $PSScriptRoot -Parent
$cache = Join-Path $PSScriptRoot "cache"
$stage = Join-Path $PSScriptRoot "stage"
$dist = Join-Path $repo "dist"

# ---- inputs
if (-not $Wheel) {
    $Wheel = (Get-ChildItem (Join-Path $dist "cytoflowgui-*.whl") | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
}
if (-not $Wheel -or -not (Test-Path $Wheel)) { throw "No wheel found: build it first (see the help of this script)." }
$Wheel = (Resolve-Path $Wheel).Path
$version = (Split-Path $Wheel -Leaf).Split("-")[1]
if (-not $HostPython) { $HostPython = Join-Path $repo ".venv\Scripts\python.exe" }
if (-not (Test-Path $HostPython)) { throw "Python for running pip not found: $HostPython (use -HostPython)" }
if (-not $Iscc) {
    foreach ($p in "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") {
        if (Test-Path $p) { $Iscc = $p; break }
    }
}
if (-not $Iscc) { throw "Inno Setup not found: winget install --id JRSoftware.InnoSetup -e --scope user" }
Write-Host "cytoflowgui $version  |  Python $PythonVersion  |  $Wheel"

# ---- 1. embeddable Python
New-Item -ItemType Directory -Force $cache | Out-Null
$zip = Join-Path $cache "python-$PythonVersion-embed-amd64.zip"
if (-not (Test-Path $zip)) {
    $url = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
    Write-Host "Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
}
$found = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
if ($found -ne $PythonSha256.ToLower()) {
    Remove-Item $zip -Force
    throw "SHA-256 of the embeddable Python does not match.`n  expected $PythonSha256`n  found    $found"
}

# ---- 2. stage: Python + application
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
$py = Join-Path $stage "python"
Expand-Archive $zip -DestinationPath $py
$tag = "python" + ($PythonVersion.Split(".")[0..1] -join "")
# enable site-packages (the embeddable Python ignores them by default)
Set-Content -Path (Join-Path $py "$tag._pth") -Encoding ascii -Value @("$tag.zip", ".", "Lib\site-packages", "import site")
New-Item -ItemType Directory -Force (Join-Path $py "Lib\site-packages") | Out-Null

& $HostPython -m pip --python (Join-Path $py "python.exe") install --disable-pip-version-check --no-warn-script-location $Wheel pip
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
# the launchers pip wrote in Scripts\ hold the path of this staging folder and nothing uses them
# (the shortcut runs "pythonw -m cytoflowgui"); an in-app update recreates them with the right path
Remove-Item (Join-Path $py "Scripts") -Recurse -Force -ErrorAction SilentlyContinue

# ---- 3. smoke test, in the staged Python (its own user-data folder, offscreen)
$tmp = Join-Path $env:TEMP "cytoflowgui-smoke-$PID"
New-Item -ItemType Directory -Force $tmp | Out-Null
$env:QT_QPA_PLATFORM = "offscreen"; $env:WIN_PD_OVERRIDE_LOCAL_APPDATA = $tmp
$smoke = "import cytoflowgui,sys; from PySide6.QtWidgets import QApplication; a=QApplication([]); " +
         "from cytoflowgui.main import MainWindow; MainWindow(); import cytoflowgui.services.updater as u; " +
         "assert u.is_installed_package(); print('smoke ok', cytoflowgui.__version__, sys.version.split()[0])"
& (Join-Path $py "python.exe") -I -c $smoke
$code = $LASTEXITCODE
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item Env:QT_QPA_PLATFORM, Env:WIN_PD_OVERRIDE_LOCAL_APPDATA -ErrorAction SilentlyContinue
if ($code -ne 0) { throw "The application does not start in the staged Python" }

# ---- 4. installer
New-Item -ItemType Directory -Force $dist | Out-Null
& $Iscc "/DAppVersion=$version" "/DStageDir=$stage" "/DOutDir=$dist" (Join-Path $PSScriptRoot "cytoflowgui.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
$exe = Join-Path $dist "cytoflowgui-$version-setup.exe"
"{0}  {1:N0} MB  sha256 {2}" -f $exe, ((Get-Item $exe).Length / 1MB), (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
