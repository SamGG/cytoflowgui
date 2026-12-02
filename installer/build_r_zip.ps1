<#
.SYNOPSIS
  Builds the R ZIP that goes with the application: a portable R, every R package the plugins need
  (including cytoElements, from the release tag published in cytoflowplugins\r_packages.json) and Pandoc.

.DESCRIPTION
  The ZIP holds one folder, R-<version>. Unzip it into %LOCALAPPDATA%\Programs\R (the application finds
  R there by itself), or anywhere and select R-<version>\bin\x64\Rscript.exe in ? > Check setup.
  1. downloads and installs R from CRAN into a staging folder (checked against SHA-256, no registry entry left),
  2. puts Pandoc in R's bin\x64 (R puts that folder on the PATH of its processes),
  3. installs the packages of all the plugins as binaries, and cytoElements from its GitHub tag,
  4. checks the result with a fresh R (packages load, a report renders, nothing comes from outside),
  5. zips the folder.

.EXAMPLE
  powershell -File cytoflowgui\installer\build_r_zip.ps1
#>
param(
    [string]$RVersion = "4.6.2",
    [string]$RSha256 = "b0b0053baa1963b6d8a28c9642d50107ef9ce2f41c8b9a90e952846c8918b38a",
    [string]$PandocVersion = "3.14",
    [string]$PandocSha256 = "0144b96e8c7b023fd382ec5ef5bdc475e873f1019d6fa72502492df2c9a94a3b",
    [string]$HostPython = "",
    [string]$PluginsRepo = ""
)
$ErrorActionPreference = "Stop"

$repo = Split-Path $PSScriptRoot -Parent
$cache = Join-Path $PSScriptRoot "cache"
$stage = Join-Path $PSScriptRoot "stage-r"
$dist = Join-Path $repo "dist"
if (-not $HostPython) { $HostPython = Join-Path $repo ".venv\Scripts\python.exe" }
if (-not $PluginsRepo) { $PluginsRepo = Join-Path (Split-Path $repo -Parent) "cytoflowplugins" }
foreach ($p in $HostPython, (Join-Path $PluginsRepo "r_packages.json")) { if (-not (Test-Path $p)) { throw "Not found: $p" } }

function Get-Verified([string]$url, [string]$file, [string]$sha) {
    if (-not (Test-Path $file)) {
        Write-Host "Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile $file -UseBasicParsing
    }
    $found = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
    if ($found -ne $sha.ToLower()) {
        Remove-Item $file -Force
        throw "SHA-256 mismatch for $url`n  expected $sha`n  found    $found"
    }
}

# ---- what the plugins need
$src = (Get-Content (Join-Path $PluginsRepo "r_packages.json") -Raw -Encoding utf8 | ConvertFrom-Json).PSObject.Properties |
    Select-Object -First 1
$srcName = $src.Name; $srcVersion = $src.Value.version
$srcUrl = "https://github.com/$($src.Value.github)/archive/refs/tags/$($src.Value.tag).tar.gz"
New-Item -ItemType Directory -Force $cache | Out-Null
$list = Join-Path $cache "r-packages.txt"
$py = @"
import sys
from pathlib import Path
from cytoflowgui.registry import discover
skip = {sys.argv[2], 'R'}
cran, bioc = {'rmarkdown', 'jsonlite', 'knitr'}, set()
for m in discover(Path(sys.argv[1])):
    if m.error is None:
        cran |= set(m.requires_r); bioc |= set(m.requires_bioc)
for n in sorted(cran - skip): print('cran:' + n)
for n in sorted(bioc - skip): print('bioc:' + n)
"@
& $HostPython -I -c $py (Join-Path $PluginsRepo "plugins") $srcName | Set-Content $list -Encoding ascii
Write-Host ("R packages of the plugins: " + ((Get-Content $list) -join " ") + "`nfrom GitHub: $srcName $srcVersion ($srcUrl)")

# ---- 1. R
$rexe = Join-Path $cache "R-$RVersion-win.exe"
Get-Verified "https://cran.r-project.org/bin/windows/base/R-$RVersion-win.exe" $rexe $RSha256
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null
$rdir = Join-Path $stage "R-$RVersion"
$uninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall"
$before = @(Get-ChildItem $uninstKey -ErrorAction SilentlyContinue | ForEach-Object { $_.PSChildName })
$log = Join-Path $stage "r-install.log"
$p = Start-Process $rexe -Wait -PassThru -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /NOICONS /DIR=`"$rdir`" /COMPONENTS=`"main,x64`" /TASKS=`"`" /LOG=`"$log`""
$rscript = Join-Path $rdir "bin\x64\Rscript.exe"
if ($p.ExitCode -ne 0 -or -not (Test-Path $rscript)) { throw "The R installer failed (exit $($p.ExitCode)); see $log" }
# the installer registers itself for uninstall: this copy is only a folder to zip, so remove that entry and the uninstaller
foreach ($k in (Get-ChildItem $uninstKey -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.PSChildName })) {
    Write-Host "Removing the uninstall entry created by the R installer: $($k.PSChildName)"
    Remove-Item $k.PSPath -Recurse -Force
}
Remove-Item (Join-Path $rdir "unins000.*") -Force -ErrorAction SilentlyContinue

# ---- 2. Pandoc
$pzip = Join-Path $cache "pandoc-$PandocVersion-windows-x86_64.zip"
Get-Verified "https://github.com/jgm/pandoc/releases/download/$PandocVersion/pandoc-$PandocVersion-windows-x86_64.zip" $pzip $PandocSha256
$ptmp = Join-Path $stage "pandoc"
Expand-Archive $pzip -DestinationPath $ptmp
Copy-Item (Join-Path $ptmp "pandoc-$PandocVersion\pandoc.exe") (Join-Path $rdir "bin\x64\pandoc.exe")
Remove-Item $ptmp -Recurse -Force

# ---- 3 + 4. packages, then a check with a fresh R. A clean environment: no user library, no Rprofile or Renviron.
$env:R_LIBS_USER = Join-Path $stage "no-user-library"
$env:R_ENVIRON_USER = Join-Path $stage "no-renviron"
$env:R_PROFILE_USER = Join-Path $stage "no-rprofile"
$env:R_LIBS = ""; $env:R_LIBS_SITE = ""
$helper = Join-Path $PSScriptRoot "build_r_library.R"
$manifest = Join-Path $rdir "ZIP-MANIFEST.txt"
& $rscript $helper install $list $srcUrl
if ($LASTEXITCODE -ne 0) { throw "Installing the R packages failed" }
& $rscript $helper check $list $srcName $srcVersion $manifest
if ($LASTEXITCODE -ne 0) { throw "The check of the R library failed" }
Remove-Item Env:R_LIBS_USER, Env:R_ENVIRON_USER, Env:R_PROFILE_USER, Env:R_LIBS, Env:R_LIBS_SITE -ErrorAction SilentlyContinue

# ---- 5. zip (bsdtar writes a regular zip with / in the entry names)
New-Item -ItemType Directory -Force $dist | Out-Null
$zip = Join-Path $dist "cytoflowgui-R-$RVersion-win-x64.zip"
Remove-Item $zip -Force -ErrorAction SilentlyContinue
& tar.exe -a -c -f $zip -C $stage "R-$RVersion"
if ($LASTEXITCODE -ne 0) { throw "tar failed" }
"{0}  {1:N0} MB  sha256 {2}" -f $zip, ((Get-Item $zip).Length / 1MB), (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
