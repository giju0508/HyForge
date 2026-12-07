param(
    [switch]$SkipUpgrade
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..")
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (Test-Path $VenvPython) {
    $Python = $VenvPython
} else {
    $Python = "py"
}

$ArgsList = @()
if ($Python -eq "py") {
    $ArgsList += "-3.14"
}
$ArgsList += (Join-Path $RepoRoot "scripts\build_release.py")
if ($SkipUpgrade) {
    $ArgsList += "--skip-upgrade"
}

& $Python @ArgsList
exit $LASTEXITCODE
