param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Start", "Stop", "Status")]
    [string]$Action,
    [ValidateSet("All", "Api", "Worker", "Web")]
    [string]$Service = "All",
    [ValidateRange(5, 120)]
    [int]$HealthTimeoutSeconds = 30,
    [string]$TushareEndpoint = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Manager = Join-Path $PSScriptRoot "service_manager.py"

$Arguments = @(
    "--action"
    $Action.ToLowerInvariant()
    "--service"
    $Service.ToLowerInvariant()
    "--health-timeout-seconds"
    $HealthTimeoutSeconds.ToString()
)
if ($TushareEndpoint) {
    $Arguments += @("--tushare-endpoint", $TushareEndpoint)
}

& $Python $Manager @Arguments
if ($LASTEXITCODE -ne 0) {
    throw "Service manager exited with code $LASTEXITCODE"
}
