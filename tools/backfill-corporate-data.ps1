param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("reference", "dividend")]
    [string]$Dataset,
    [Parameter(Mandatory = $true)]
    [datetime]$StartDate,
    [Parameter(Mandatory = $true)]
    [datetime]$EndDate,
    [ValidateRange(1, 250)]
    [int]$MaxTradeDays = 250,
    [ValidateRange(1, 500)]
    [int]$MaxSecurities = 250,
    [ValidateRange(1, 100)]
    [int]$MaxSegments = 100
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
            throw "$Dataset backfill exceeded the configured segment limit."
        }

        if ($Dataset -eq "reference") {
            $Arguments = @(
                "-m", "app.sync_cli", "--reference-backfill",
                "--backfill-start", $StartValue,
                "--backfill-end", $EndValue,
                "--max-trade-days", $MaxTradeDays.ToString()
            )
            $ProcessedField = "processed_trade_days"
            $RemainingField = "remaining_trade_days"
        }
        else {
            $Arguments = @(
                "-m", "app.sync_cli", "--dividend-backfill",
                "--backfill-start", $StartValue,
                "--backfill-end", $EndValue,
                "--max-securities", $MaxSecurities.ToString()
            )
            $ProcessedField = "processed_securities"
            $RemainingField = "remaining_securities"
        }

        $Output = & $Python $Arguments
        if ($LASTEXITCODE -ne 0) {
            [pscustomobject]@{
                segment = $Segment
                dataset = $Dataset
                status = "retrying"
                message = "Segment failed; retrying after cooldown."
            } | ConvertTo-Json -Compress
            Start-Sleep -Seconds 30
            continue
        }
        $Payload = $Output | Select-Object -Last 1 | ConvertFrom-Json
        $Processed = [int]$Payload.result.$ProcessedField
        $Remaining = [int]$Payload.result.$RemainingField
        [pscustomobject]@{
            segment = $Segment
            dataset = $Dataset
            job_id = $Payload.job_id
            status = $Payload.status
            processed = $Processed
            remaining = $Remaining
        } | ConvertTo-Json -Compress

        if ($Processed -eq 0 -and $Remaining -gt 0) {
            throw "$Dataset backfill made no progress."
        }
        if ($Payload.status -eq "partial") {
            Start-Sleep -Seconds 15
        }
    } while ($Remaining -gt 0)
}
finally {
    Pop-Location
}
