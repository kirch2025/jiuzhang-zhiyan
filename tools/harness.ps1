param(
    [Parameter(Mandatory = $true)]
    [ValidateSet(
        "bootstrap",
        "bootstrap-admin",
        "auth-status",
        "audit-status",
        "audit-initialize",
        "migrate-master-key",
        "harden-database-roles",
        "check",
        "test",
        "test-integration",
        "test-risk-coverage",
        "test-browser",
        "build",
        "migrate",
        "database-performance",
        "database-analyze-core",
        "refresh-read-models",
        "sync-foundation",
        "backfill-daily",
        "backfill-reference",
        "backfill-dividends",
        "sync-financials",
        "backfill-financial-history",
        "complete-financials",
        "sync-industry-history",
        "industry-history-status",
        "sync-security-identities",
        "calculate-factors",
        "research-factors",
        "research-fundamentals",
        "fundamental-status",
        "research-fundamental-candidates",
        "fundamental-candidate-status",
        "refresh-fundamental-candidates",
        "fundamental-current-status",
        "research-growth-breakout",
        "growth-breakout-status",
        "research-growth-patterns",
        "growth-pattern-status",
        "research-growth-conditions",
        "growth-condition-status",
        "research-growth-industry-balance",
        "growth-industry-balance-status",
        "research-growth-market-regimes",
        "growth-market-regime-status",
        "linear-model",
        "turnover-control",
        "score-stability",
        "executable-portfolio",
        "terminal-positions",
        "portfolio-nav",
        "broker-execution",
        "risk-monitor",
        "forward-advancement",
        "forward-shadow",
        "forward-account",
        "forward-stability",
        "intraday-subscriptions",
        "intraday-minute-poc",
        "backtest-readiness",
        "backtest-short-baseline",
        "backtest-medium-baseline",
        "backtest-model-fair-comparison",
        "backtest-model-portfolio-attribution",
        "backtest-medium-turnover-buffer",
        "backtest-port-beta-r1",
        "backtest-port-beta-diagnostic",
        "backtest-port-beta-factor-attribution",
        "backtest-lightgbm-ablation",
        "backtest-port-beta-soft-adjustment",
        "backtest-model-stability",
        "backtest-model-stability-plan",
        "backtest-diagnose",
        "backtest-stability",
        "backtest-stability-plan",
        "backtest-turnover-candidate",
        "backtest-turnover-diagnose",
        "backtest-turnover-exit-candidate",
        "model-research-check",
        "model-horizon-stability",
        "research-assets",
        "industry-leader-observation",
        "research-advance",
        "tradeability",
        "dev-start",
        "dev-stop",
        "dev-status",
        "dev-web",
        "dev-api"
    )]
    [string]$Task,
    [datetime]$StartDate,
    [datetime]$EndDate,
    [ValidateRange(1, 250)]
    [int]$MaxTradeDays = 20,
    [ValidateRange(1, 500)]
    [int]$MaxSecurities = 100,
    [ValidateRange(1, 20)]
    [int]$QuarterLimit = 8,
    [ValidateRange(1, 10)]
    [int]$AnnualYears = 5,
    [ValidateSet(
        "adjustment_factor",
        "trading_halt",
        "daily_basic",
        "price_limit",
        "st_status"
    )]
    [string[]]$ReferenceDataset,
    [string]$RunId,
    [switch]$Force,
    [switch]$UntilComplete
)

$ErrorActionPreference = "Stop"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[Console]::InputEncoding = $Utf8NoBom
[Console]::OutputEncoding = $Utf8NoBom
$OutputEncoding = $Utf8NoBom
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$WebRoot = Join-Path $RepoRoot "apps\web"
$ApiRoot = Join-Path $RepoRoot "apps\api"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

function Invoke-Checked {
    param([string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory)
    Push-Location $WorkingDirectory
    try {
        & $FilePath @Arguments
        if ($LASTEXITCODE -ne 0) {
            throw "$FilePath exited with code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

function Resolve-BootstrapPython {
    if ($env:JIUZHANG_PYTHON -and (Test-Path $env:JIUZHANG_PYTHON)) {
        return $env:JIUZHANG_PYTHON
    }
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) { return $python.Source }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { return $py.Source }
    throw "Python 3.12+ not found. Set JIUZHANG_PYTHON to the Python executable."
}

function Test-ManagedWebRunning {
    $MetadataPath = Join-Path $RepoRoot "var\run\web.json"
    if (-not (Test-Path -LiteralPath $MetadataPath)) {
        return $false
    }
    try {
        $Metadata = Get-Content -LiteralPath $MetadataPath -Raw -Encoding UTF8 | ConvertFrom-Json
        return $null -ne (Get-Process -Id ([int]$Metadata.pid) -ErrorAction SilentlyContinue)
    }
    catch {
        return $false
    }
}

function Invoke-WebServiceControl {
    param([ValidateSet("Start", "Stop")][string]$Action)
    Invoke-Checked "powershell.exe" @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-File", (Join-Path $PSScriptRoot "service-control.ps1"),
        "-Action", $Action,
        "-Service", "Web"
    ) $RepoRoot
}

switch ($Task) {
    "bootstrap" {
        if (-not (Test-Path $VenvPython)) {
            $BootstrapPython = Resolve-BootstrapPython
            Invoke-Checked $BootstrapPython @("-m", "venv", (Join-Path $RepoRoot ".venv")) $RepoRoot
        }
        Invoke-Checked $VenvPython @("-m", "pip", "install", "-e", ".[dev]") $ApiRoot
        Invoke-Checked "npm.cmd" @("install", "--no-audit", "--no-fund") $WebRoot
    }
    "bootstrap-admin" {
        Invoke-Checked $VenvPython @(
            "-m", "app.auth_cli", "bootstrap-admin", "--username", "admin"
        ) $ApiRoot
    }
    "auth-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.auth_cli", "admin-status", "--username", "admin"
        ) $ApiRoot
    }
    "audit-status" {
        Invoke-Checked $VenvPython @("-m", "app.audit_cli", "status") $ApiRoot
    }
    "audit-initialize" {
        Invoke-Checked $VenvPython @("-m", "app.audit_cli", "initialize") $ApiRoot
    }
    "migrate-master-key" {
        Invoke-Checked $VenvPython @(
            (Join-Path $PSScriptRoot "migrate_dpapi_machine_scope.py")
        ) $RepoRoot
    }
    "harden-database-roles" {
        Invoke-Checked $VenvPython @(
            (Join-Path $PSScriptRoot "provision_database_roles.py")
        ) $RepoRoot
    }
    "check" {
        Invoke-Checked $VenvPython @("-m", "ruff", "check", "app", "tests") $ApiRoot
        Invoke-Checked $VenvPython @("-m", "mypy", "app") $ApiRoot
        Invoke-Checked $VenvPython @(
            "-m", "ruff", "check",
            "tools\service_manager.py",
            "tools\managed_process_wrapper.py",
            "tools\web_watchdog.py",
            "tools\migrate_dpapi_machine_scope.py"
            "tools\provision_database_roles.py"
        ) $RepoRoot
        Invoke-Checked "npm.cmd" @("run", "lint") $WebRoot
        Invoke-Checked "npm.cmd" @("run", "typecheck") $WebRoot
    }
    "test" {
        $PytestTempRoot = Join-Path $RepoRoot "var\test-tmp"
        New-Item -ItemType Directory -Force -Path $PytestTempRoot | Out-Null
        $PytestBaseTemp = Join-Path $PytestTempRoot (
            "pytest-{0}-{1}" -f $PID, [DateTime]::UtcNow.ToString("yyyyMMddHHmmssfff")
        )
        Invoke-Checked $VenvPython @(
            "-m", "pytest", "--basetemp", $PytestBaseTemp
        ) $ApiRoot
        Invoke-Checked "npm.cmd" @("test") $WebRoot
    }
    "test-integration" {
        $env:JIUZHANG_REQUIRE_POSTGRES_INTEGRATION = "1"
        Invoke-Checked $VenvPython @(
            "-m", "pytest", "-m", "postgres_integration",
            "tests\test_postgres_integration.py"
        ) $ApiRoot
    }
    "test-risk-coverage" {
        Invoke-Checked $VenvPython @(
            "-m", "pytest", "tests\test_api.py", "tests\test_migrations.py",
            "--cov=app.config_store", "--cov=app.key_provider",
            "--cov=app.migrations", "--cov-report=term-missing",
            "--cov-fail-under=80"
        ) $ApiRoot
    }
    "test-browser" {
        Invoke-Checked "powershell.exe" @(
            "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", (Join-Path $PSScriptRoot "harness.ps1"), "dev-start"
        ) $RepoRoot
        Invoke-Checked "npm.cmd" @("run", "test:e2e") $WebRoot
    }
    "build" {
        $WebWasRunning = Test-ManagedWebRunning
        if ($WebWasRunning) {
            Write-Host "Web is running; pausing Web and its bounded watchdog before build."
            Invoke-WebServiceControl -Action "Stop"
        }
        try {
            Invoke-Checked "npm.cmd" @("run", "build") $WebRoot
        }
        finally {
            if ($WebWasRunning) {
                Write-Host "Build finished; restoring Web and its bounded watchdog."
                Invoke-WebServiceControl -Action "Start"
            }
        }
    }
    "migrate" {
        Invoke-Checked $VenvPython @("-m", "app.sync_cli", "--migrate-only") $ApiRoot
    }
    "research-assets" {
        Invoke-Checked $VenvPython @(
            "-m", "app.research_asset_governance_cli", "--limit", "120",
            "--summary-only"
        ) $ApiRoot
    }
    "database-performance" {
        $PerformanceRoot = Join-Path $RepoRoot "var\performance"
        $Output = Join-Path $PerformanceRoot "postgresql-latest.json"
        Invoke-Checked $VenvPython @(
            "-m", "app.database_performance_cli",
            "--output", $Output
        ) $ApiRoot
        $CapturedAt = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
        $HistoryOutput = Join-Path $PerformanceRoot "postgresql-$CapturedAt.json"
        Copy-Item -LiteralPath $Output -Destination $HistoryOutput
        Write-Host "PostgreSQL performance history: $HistoryOutput"
    }
    "database-analyze-core" {
        Invoke-Checked $VenvPython @(
            "-m", "app.database_maintenance_cli",
            "--job-type", "core_market_statistics"
        ) $ApiRoot
    }
    "refresh-read-models" {
        Invoke-Checked $VenvPython @("-m", "app.read_model_cli") $ApiRoot
    }
    "sync-foundation" {
        Invoke-Checked $VenvPython @("-m", "app.sync_cli") $ApiRoot
    }
    "backfill-daily" {
        if ($UntilComplete) {
            if (-not $StartDate -or -not $EndDate) {
                throw "backfill-daily -UntilComplete requires -StartDate and -EndDate."
            }
            $RangeScript = Join-Path $PSScriptRoot "backfill-range.ps1"
            Invoke-Checked "powershell.exe" @(
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                $RangeScript,
                "-StartDate",
                $StartDate.ToString("yyyy-MM-dd"),
                "-EndDate",
                $EndDate.ToString("yyyy-MM-dd"),
                "-MaxTradeDays",
                $MaxTradeDays.ToString()
            ) $RepoRoot
            break
        }
        $Arguments = @("-m", "app.sync_cli", "--daily-backfill")
        if ($StartDate) {
            $Arguments += @("--backfill-start", $StartDate.ToString("yyyy-MM-dd"))
        }
        if ($EndDate) {
            $Arguments += @("--backfill-end", $EndDate.ToString("yyyy-MM-dd"))
        }
        $Arguments += @("--max-trade-days", $MaxTradeDays.ToString())
        if ($Force) {
            $Arguments += "--force"
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backfill-reference" {
        if ($UntilComplete) {
            if (-not $StartDate -or -not $EndDate) {
                throw "backfill-reference -UntilComplete requires -StartDate and -EndDate."
            }
            $CorporateScript = Join-Path $PSScriptRoot "backfill-corporate-data.ps1"
            Invoke-Checked "powershell.exe" @(
                "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", $CorporateScript,
                "-Dataset", "reference",
                "-StartDate", $StartDate.ToString("yyyy-MM-dd"),
                "-EndDate", $EndDate.ToString("yyyy-MM-dd"),
                "-MaxTradeDays", $MaxTradeDays.ToString()
            ) $RepoRoot
            break
        }
        $Arguments = @("-m", "app.sync_cli", "--reference-backfill")
        if ($StartDate) {
            $Arguments += @("--backfill-start", $StartDate.ToString("yyyy-MM-dd"))
        }
        if ($EndDate) {
            $Arguments += @("--backfill-end", $EndDate.ToString("yyyy-MM-dd"))
        }
        $Arguments += @("--max-trade-days", $MaxTradeDays.ToString())
        foreach ($Dataset in $ReferenceDataset) {
            $Arguments += @("--reference-dataset", $Dataset)
        }
        if ($Force) {
            $Arguments += "--force"
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backfill-dividends" {
        if ($UntilComplete) {
            if (-not $StartDate -or -not $EndDate) {
                throw "backfill-dividends -UntilComplete requires -StartDate and -EndDate."
            }
            $CorporateScript = Join-Path $PSScriptRoot "backfill-corporate-data.ps1"
            Invoke-Checked "powershell.exe" @(
                "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", $CorporateScript,
                "-Dataset", "dividend",
                "-StartDate", $StartDate.ToString("yyyy-MM-dd"),
                "-EndDate", $EndDate.ToString("yyyy-MM-dd"),
                "-MaxSecurities", $MaxSecurities.ToString()
            ) $RepoRoot
            break
        }
        $Arguments = @("-m", "app.sync_cli", "--dividend-backfill")
        if ($StartDate) {
            $Arguments += @("--backfill-start", $StartDate.ToString("yyyy-MM-dd"))
        }
        if ($EndDate) {
            $Arguments += @("--backfill-end", $EndDate.ToString("yyyy-MM-dd"))
        }
        $Arguments += @("--max-securities", $MaxSecurities.ToString())
        if ($Force) {
            $Arguments += "--force"
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "sync-financials" {
        $Arguments = @(
            "-m", "app.financial_sync_cli",
            "--quarter-limit", $QuarterLimit.ToString(),
            "--annual-years", $AnnualYears.ToString()
        )
        if ($RunId) {
            $Arguments += @("--run-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backfill-financial-history" {
        if (-not $StartDate -or -not $EndDate) {
            throw "backfill-financial-history requires -StartDate and -EndDate."
        }
        Invoke-Checked $VenvPython @(
            "-m", "app.financial_sync_cli",
            "--history-start-period", $StartDate.ToString("yyyy-MM-dd"),
            "--history-end-period", $EndDate.ToString("yyyy-MM-dd")
        ) $ApiRoot
    }
    "complete-financials" {
        $Arguments = @(
            "-m", "app.financial_sync_cli",
            "--complete-candidate-cashflows",
            "--max-announcement-dates", "20"
        )
        if ($RunId) {
            $Arguments += @("--run-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "sync-industry-history" {
        Invoke-Checked $VenvPython @(
            "-m", "app.industry_history_cli"
        ) $ApiRoot
    }
    "industry-history-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.industry_history_cli", "--latest"
        ) $ApiRoot
    }
    "sync-security-identities" {
        Invoke-Checked $VenvPython @(
            "-m", "app.security_identity_cli"
        ) $ApiRoot
    }
    "calculate-factors" {
        if (-not $StartDate -or -not $EndDate) {
            throw "calculate-factors requires -StartDate and -EndDate."
        }
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--calculate-factors",
            "--factor-start", $StartDate.ToString("yyyy-MM-dd"),
            "--factor-end", $EndDate.ToString("yyyy-MM-dd")
        ) $ApiRoot
    }
    "research-factors" {
        if (-not $StartDate -or -not $EndDate) {
            throw "research-factors requires -StartDate and -EndDate."
        }
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--research-factors",
            "--research-start", $StartDate.ToString("yyyy-MM-dd"),
            "--research-end", $EndDate.ToString("yyyy-MM-dd")
        ) $ApiRoot
    }
    "research-fundamentals" {
        if (-not $StartDate -or -not $EndDate) {
            throw "research-fundamentals requires -StartDate and -EndDate."
        }
        Invoke-Checked $VenvPython @(
            "-m", "app.fundamental_factor_research_cli",
            "--start-date", $StartDate.ToString("yyyy-MM-dd"),
            "--end-date", $EndDate.ToString("yyyy-MM-dd")
        ) $ApiRoot
    }
    "fundamental-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.fundamental_factor_research_cli", "--latest"
        ) $ApiRoot
    }
    "research-fundamental-candidates" {
        $Arguments = @("-m", "app.fundamental_factor_candidate_cli")
        if ($RunId) {
            $Arguments += @("--source-research-run-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "fundamental-candidate-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.fundamental_factor_candidate_cli", "--latest"
        ) $ApiRoot
    }
    "refresh-fundamental-candidates" {
        Invoke-Checked $VenvPython @(
            "-m", "app.fundamental_factor_current_cli"
        ) $ApiRoot
    }
    "fundamental-current-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.fundamental_factor_current_cli", "--latest"
        ) $ApiRoot
    }
    "research-growth-breakout" {
        if (-not $StartDate -or -not $EndDate) {
            throw "research-growth-breakout requires -StartDate and -EndDate."
        }
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_research_cli",
            "--start-date", $StartDate.ToString("yyyy-MM-dd"),
            "--end-date", $EndDate.ToString("yyyy-MM-dd")
        ) $ApiRoot
    }
    "growth-breakout-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_research_cli", "--latest"
        ) $ApiRoot
    }
    "research-growth-patterns" {
        if (-not $StartDate -or -not $EndDate) {
            throw "research-growth-patterns requires -StartDate and -EndDate."
        }
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_pattern_research_cli",
            "--start-date", $StartDate.ToString("yyyy-MM-dd"),
            "--end-date", $EndDate.ToString("yyyy-MM-dd")
        ) $ApiRoot
    }
    "growth-pattern-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_pattern_research_cli", "--latest"
        ) $ApiRoot
    }
    "research-growth-conditions" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_condition_research_cli"
        ) $ApiRoot
    }
    "growth-condition-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_condition_research_cli", "--latest"
        ) $ApiRoot
    }
    "research-growth-industry-balance" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_industry_balance_cli"
        ) $ApiRoot
    }
    "growth-industry-balance-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_industry_balance_cli", "--latest"
        ) $ApiRoot
    }
    "research-growth-market-regimes" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_market_regime_cli"
        ) $ApiRoot
    }
    "growth-market-regime-status" {
        Invoke-Checked $VenvPython @(
            "-m", "app.growth_breakout_market_regime_cli", "--latest"
        ) $ApiRoot
    }
    "linear-model" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--linear-factor-model"
        ) $ApiRoot
    }
    "turnover-control" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--turnover-control-model"
        ) $ApiRoot
    }
    "score-stability" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--score-stability-model"
        ) $ApiRoot
    }
    "executable-portfolio" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--executable-portfolio-model"
        ) $ApiRoot
    }
    "terminal-positions" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--terminal-position-model"
        ) $ApiRoot
    }
    "portfolio-nav" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--portfolio-nav-ledger"
        ) $ApiRoot
    }
    "broker-execution" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--broker-execution"
        ) $ApiRoot
    }
    "risk-monitor" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--risk-monitor"
        ) $ApiRoot
    }
    "forward-advancement" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--forward-advancement"
        ) $ApiRoot
    }
    "forward-shadow" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--forward-shadow"
        ) $ApiRoot
    }
    "forward-account" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--forward-account"
        ) $ApiRoot
    }
    "forward-stability" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--forward-stability"
        ) $ApiRoot
    }
    "intraday-subscriptions" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--intraday-rebuild-subscriptions"
        ) $ApiRoot
    }
    "intraday-minute-poc" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--intraday-minute-poc"
        ) $ApiRoot
    }
    "backtest-readiness" {
        Invoke-Checked $VenvPython @(
            "-m", "app.backtest_cli"
        ) $ApiRoot
    }
    "backtest-short-baseline" {
        $Arguments = @("-m", "app.short_backtest_cli")
        if ($StartDate) {
            $Arguments += @("--start", $StartDate.ToString("yyyy-MM-dd"))
        }
        if ($EndDate) {
            $Arguments += @("--end", $EndDate.ToString("yyyy-MM-dd"))
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-medium-baseline" {
        $Arguments = @("-m", "app.medium_backtest_cli")
        if ($StartDate) {
            $Arguments += @("--start", $StartDate.ToString("yyyy-MM-dd"))
        }
        if ($EndDate) {
            $Arguments += @("--end", $EndDate.ToString("yyyy-MM-dd"))
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-model-fair-comparison" {
        $Arguments = @("-m", "app.model_fair_backtest_cli")
        if ($StartDate) {
            $Arguments += @("--start", $StartDate.ToString("yyyy-MM-dd"))
        }
        if ($EndDate) {
            $Arguments += @("--end", $EndDate.ToString("yyyy-MM-dd"))
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-model-portfolio-attribution" {
        $Arguments = @("-m", "app.model_portfolio_attribution_cli")
        if ($RunId) {
            $Arguments += @("--batch-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-medium-turnover-buffer" {
        $Arguments = @("-m", "app.medium_turnover_candidate_cli")
        if ($RunId) {
            $Arguments += @("--batch-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-port-beta-r1" {
        $Arguments = @("-m", "app.portfolio_beta_candidate_cli")
        if ($RunId) {
            $Arguments += @("--batch-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-port-beta-diagnostic" {
        $Arguments = @("-m", "app.portfolio_beta_exposure_diagnostic_cli")
        if ($RunId) {
            $Arguments += @("--batch-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-port-beta-factor-attribution" {
        $Arguments = @("-m", "app.portfolio_beta_factor_attribution_cli")
        if ($RunId) {
            $Arguments += @("--diagnostic-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-lightgbm-ablation" {
        $Arguments = @("-m", "app.lightgbm_ablation_cli")
        if ($RunId) {
            $Arguments += @("--attribution-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-port-beta-soft-adjustment" {
        $Arguments = @("-m", "app.portfolio_beta_soft_adjustment_cli")
        if ($RunId) {
            $Arguments += @("--ablation-batch-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-model-stability" {
        Invoke-Checked $VenvPython @(
            "-m", "app.model_stability_cli"
        ) $ApiRoot
    }
    "backtest-model-stability-plan" {
        Invoke-Checked $VenvPython @(
            "-m", "app.model_stability_cli", "--plan-only"
        ) $ApiRoot
    }
    "backtest-diagnose" {
        $Arguments = @("-m", "app.backtest_diagnostic_cli")
        if ($RunId) {
            $Arguments += @("--run-id", $RunId)
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "backtest-stability" {
        Invoke-Checked $VenvPython @(
            "-m", "app.backtest_stability_cli"
        ) $ApiRoot
    }
    "backtest-stability-plan" {
        Invoke-Checked $VenvPython @(
            "-m", "app.backtest_stability_cli", "--plan-only"
        ) $ApiRoot
    }
    "backtest-turnover-candidate" {
        Invoke-Checked $VenvPython @(
            "-m", "app.backtest_turnover_candidate_cli"
        ) $ApiRoot
    }
    "backtest-turnover-diagnose" {
        Invoke-Checked $VenvPython @(
            "-m", "app.backtest_turnover_diagnostic_cli"
        ) $ApiRoot
    }
    "backtest-turnover-exit-candidate" {
        Invoke-Checked $VenvPython @(
            "-m", "app.backtest_turnover_exit_candidate_cli"
        ) $ApiRoot
    }
    "model-research-check" {
        Invoke-Checked $VenvPython @(
            "-m", "app.model_research_cli"
        ) $ApiRoot
    }
    "model-horizon-stability" {
        Invoke-Checked $VenvPython @(
            "-m", "app.model_horizon_stability_cli"
        ) $ApiRoot
    }
    "industry-leader-observation" {
        Invoke-Checked $VenvPython @(
            "-m", "app.industry_leader_observation_cli"
        ) $ApiRoot
    }
    "research-advance" {
        Invoke-Checked $VenvPython @(
            "-m", "app.sync_cli",
            "--research-advance"
        ) $ApiRoot
    }
    "tradeability" {
        $Arguments = @(
            "-m", "app.sync_cli",
            "--calculate-tradeability"
        )
        if ($RunId) {
            $Arguments = @(
                "-m", "app.sync_cli",
                "--resume-tradeability-run", $RunId
            )
        }
        if ($StartDate) {
            if ($RunId) {
                throw "tradeability -RunId cannot be combined with -StartDate."
            }
            $Arguments += @(
                "--tradeability-start",
                $StartDate.ToString("yyyy-MM-dd")
            )
        }
        if ($EndDate) {
            if ($RunId) {
                throw "tradeability -RunId cannot be combined with -EndDate."
            }
            $Arguments += @(
                "--tradeability-end",
                $EndDate.ToString("yyyy-MM-dd")
            )
        }
        Invoke-Checked $VenvPython $Arguments $ApiRoot
    }
    "dev-web" {
        Invoke-WebServiceControl -Action "Start"
    }
    "dev-api" {
        Invoke-Checked "powershell.exe" @(
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", (Join-Path $PSScriptRoot "service-control.ps1"),
            "-Action", "Start",
            "-Service", "Api"
        ) $RepoRoot
    }
    "dev-start" {
        Invoke-Checked "powershell.exe" @(
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", (Join-Path $PSScriptRoot "service-control.ps1"),
            "-Action", "Start",
            "-Service", "All"
        ) $RepoRoot
    }
    "dev-stop" {
        Invoke-Checked "powershell.exe" @(
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", (Join-Path $PSScriptRoot "service-control.ps1"),
            "-Action", "Stop",
            "-Service", "All"
        ) $RepoRoot
    }
    "dev-status" {
        Invoke-Checked "powershell.exe" @(
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", (Join-Path $PSScriptRoot "service-control.ps1"),
            "-Action", "Status",
            "-Service", "All"
        ) $RepoRoot
    }
}
