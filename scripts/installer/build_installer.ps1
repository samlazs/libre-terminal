# Builds Libre-Terminal-Setup.exe (Inno Setup 6) from the same files as Libre-Terminal-Windows.zip.
#   build_installer.ps1                   stage the release files, compile the installer, print its path, size and SHA-256
#   build_installer.ps1 -StageOnly        stage the files and stop (no Inno Setup needed); prints the file count and folder
#   -Version 1.5.0                        must equal terminal\version.py (a leading v is ignored); default: terminal\version.py
#   -StageDir / -OutputDir                defaults: local\installer\stage and local\installer\out
#   -SignTool "signtool.exe sign /fd sha256 /a $f"
#                                         Authenticode signing command for ISCC (Inno's $f is the file; use $q for a quote)
# The staged folder is project_check.windows_release_files() plus READ-ME-FIRST.txt and BUILD-INFO.json: exactly the ZIP.
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$OutputDir = "",
    [string]$StageDir = "",
    [string]$SignTool = "",
    [switch]$StageOnly,
    [string]$Version = ""
)
$ErrorActionPreference = "Stop"
# ISCC needs Inno's $f file placeholder in the sign command; refuse anything else before staging
if ($SignTool -and $SignTool -notlike '*$f*') { throw "-SignTool must contain `$f (Inno Setup's file placeholder): $SignTool" }

$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$iss = Join-Path $PSScriptRoot "libre-terminal.iss"
function Resolve-Full([string]$p) { return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p).TrimEnd('\') }
if (-not $OutputDir) { $OutputDir = Join-Path $root "local\installer\out" }
if (-not $StageDir) { $StageDir = Join-Path $root "local\installer\stage" }
$OutputDir = Resolve-Full $OutputDir
$StageDir = Resolve-Full $StageDir

# the repository's Python when installed, otherwise the python on PATH (CI)
$py = Join-Path $root ".venv-v5\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $py)) {
    $found = Get-Command python -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "*\WindowsApps\*" } | Select-Object -First 1
    if (-not $found) { throw "No Python found: install the terminal (Install.cmd) or put python on PATH." }
    $py = $found.Source
}

$fileVersion = (Select-String -LiteralPath (Join-Path $root "terminal\version.py") -Pattern '^VERSION\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
if (-not $Version) { $Version = $fileVersion }
$Version = $Version.TrimStart("v", "V")
if ($Version -ne $fileVersion) { throw "Version $Version does not match terminal\version.py ($fileVersion)." }
if ($Version -notmatch '^\d+(\.\d+){1,3}$') { throw "Version '$Version' is not a dotted number." }

# stage: replace a previous stage, never an unrelated folder
if (Test-Path -LiteralPath $StageDir) {
    $existing = @(Get-ChildItem -LiteralPath $StageDir -Force)
    $isStage = (Test-Path -LiteralPath (Join-Path $StageDir "BUILD-INFO.json")) -and (Test-Path -LiteralPath (Join-Path $StageDir "READ-ME-FIRST.txt"))
    $holdsRepo = ($root + "\").StartsWith($StageDir + "\", [StringComparison]::OrdinalIgnoreCase)
    if ($holdsRepo -or ($existing.Count -gt 0 -and -not $isStage)) {
        throw "Refusing to clear $StageDir : it is not a folder this script staged. Use an empty or new -StageDir."
    }
    Remove-Item -LiteralPath $StageDir -Recurse -Force
}
& $py (Join-Path $root "scripts\project_check.py") stage-windows $StageDir
if ($LASTEXITCODE -ne 0) { throw "Staging the release files failed (exit code $LASTEXITCODE)." }
$count = @(Get-ChildItem -LiteralPath $StageDir -Recurse -File -Force).Count
Write-Host "Staged $count files in $StageDir"
if ($StageOnly) { exit 0 }

# compile
$iscc = $null
$cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($cmd) { $iscc = $cmd.Source }
if (-not $iscc) {
    $candidates = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
        (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
    )
    foreach ($c in $candidates) { if ($c -and (Test-Path -LiteralPath $c)) { $iscc = $c; break } }
}
if (-not $iscc) { throw "ISCC.exe (Inno Setup 6) was not found. Install it from https://jrsoftware.org/isdl.php or run with -StageOnly." }

# the .iss reads these (a quoted /D define would break on paths with spaces)
$env:LT_APP_VERSION = $Version
$env:LT_STAGE_DIR = $StageDir
$env:LT_OUTPUT_DIR = $OutputDir
$isccArgs = @()
if ($SignTool) {
    $env:LT_SIGNTOOL = "libreterminalsign"
    $isccArgs += "/Slibreterminalsign=$SignTool"
} else {
    Remove-Item Env:LT_SIGNTOOL -ErrorAction SilentlyContinue
}
$isccArgs += $iss
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
& $iscc @isccArgs
if ($LASTEXITCODE -ne 0) { throw "ISCC.exe failed (exit code $LASTEXITCODE)." }

$exe = Join-Path $OutputDir "Libre-Terminal-Setup.exe"
if (-not (Test-Path -LiteralPath $exe)) { throw "ISCC.exe reported success but $exe is missing." }
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash.ToLowerInvariant()
$bytes = (Get-Item -LiteralPath $exe).Length
Write-Host "Installer: $exe"
Write-Host "Size:      $bytes bytes"
Write-Host "SHA-256:   $hash"
