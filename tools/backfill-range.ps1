param(
    [Parameter(Mandatory = $true)]
    [datetime]$StartDate,
    [Parameter(Mandatory = $true)]
    [datetime]$EndDate,
    [ValidateRange(1, 250)]
    [int]$MaxTradeDays = 250,
    [ValidateRange(1, 100)]
    [int]$MaxSegments = 50
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$ApiRoot = Join-Path $RepoRoot "apps\api"
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$StartValue = $StartDate.ToString("yyyy-MM-dd")
$EndValue = $EndDate.ToString("yyyy-MM-dd")
$Segment = 0

Push-Location $ApiRoot
try {
    do {
        $Segment += 1
        if ($Segment -gt $MaxSegments) {
            throw "Historical backfill exceeded the configured segment limit."
        }

        $Output = & $Python @(
            "-m",
            "app.sync_cli",
            "--daily-backfill",
            "--backfill-start",
            $StartValue,
            "--backfill-end",
            $EndValue,
            "--max-trade-days",
            $MaxTradeDays.ToString()
        )
        if ($LASTEXITCODE -ne 0) {
            throw "Historical backfill segment failed."
        }

        $Payload = $Output | Select-Object -Last 1 | ConvertFrom-Json
        $Processed = [int]$Payload.result.processed_trade_days
        $Remaining = [int]$Payload.result.remaining_trade_days
        [pscustomobject]@{
            segment = $Segment
            job_id = $Payload.job_id
            status = $Payload.status
            processed_trade_days = $Processed
            remaining_trade_days = $Remaining
        } | ConvertTo-Json -Compress

        if ($Processed -eq 0 -and $Remaining -gt 0) {
            throw "Historical backfill made no progress."
        }
    } while ($Remaining -gt 0)
}
finally {
    Pop-Location
}
