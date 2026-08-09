param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern("^\d{4}-\d{2}-\d{2}$")]
    [string]$StartDate,
    [Parameter(Mandatory = $true)]
    [ValidatePattern("^\d{4}-\d{2}-\d{2}$")]
    [string]$EndDate,
    [ValidateRange(1, 50)]
    [int]$SegmentTradeDays = 20,
    [ValidateRange(1, 10)]
    [int]$MaxSegments = 5,
    [ValidateRange(30, 300)]
    [int]$JobTimeoutSeconds = 120,
    [string]$ApiBase = "http://127.0.0.1:8000"
)

$ErrorActionPreference = "Stop"
$start = [DateTime]::ParseExact($StartDate, "yyyy-MM-dd", $null)
$end = [DateTime]::ParseExact($EndDate, "yyyy-MM-dd", $null)
if ($start -gt $end) {
    throw "StartDate must not be later than EndDate."
}

for ($segment = 1; $segment -le $MaxSegments; $segment++) {
    $body = @{
        start_date = $StartDate
        end_date = $EndDate
        max_trade_days = $SegmentTradeDays
        datasets = @("price_limit", "st_status")
        force = $false
    } | ConvertTo-Json
    $queued = Invoke-RestMethod `
        -Method Post `
        -Uri "$ApiBase/api/v1/data/sync/reference-backfill" `
        -ContentType "application/json" `
        -Body $body
    $deadline = (Get-Date).AddSeconds($JobTimeoutSeconds)
    do {
        Start-Sleep -Milliseconds 750
        $job = Invoke-RestMethod `
            -Uri "$ApiBase/api/v1/data/sync/jobs/$($queued.job_id)"
        if ($job.status -in @("succeeded", "partial", "failed")) {
            break
        }
    } while ((Get-Date) -lt $deadline)

    if ($job.status -notin @("succeeded", "partial", "failed")) {
        throw "Job $($queued.job_id) exceeded the bounded timeout."
    }
    $datasetSummary = @(
        $job.result.datasets | Group-Object dataset | ForEach-Object {
            $group = @($_.Group)
            [ordered]@{
                dataset = $_.Name
                batches = $group.Count
                succeeded_batches = @(
                    $group | Where-Object { $_.status -eq "succeeded" }
                ).Count
                accepted = ($group | Measure-Object accepted_count -Sum).Sum
                rejected = ($group | Measure-Object rejected_count -Sum).Sum
                out_of_scope = (
                    $group | Measure-Object out_of_scope_skipped_count -Sum
                ).Sum
            }
        }
    )
    [ordered]@{
        segment = $segment
        job_id = $job.id
        status = $job.status
        processed_trade_days = $job.result.processed_trade_days
        remaining_trade_days = $job.result.remaining_trade_days
        circuit_breaker_triggered = $job.result.circuit_breaker_triggered
        datasets = $datasetSummary
    } | ConvertTo-Json -Compress -Depth 6

    if (
        $job.status -ne "succeeded" -or
        $job.result.circuit_breaker_triggered
    ) {
        throw "Backfill stopped because a data-quality or source gate failed."
    }
    if ([int]$job.result.remaining_trade_days -eq 0) {
        break
    }
}
