[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("menu", "start", "stop", "restart", "status", "health", "files", "logs", "doctor", "check", "open", "help")]
    [string]$Action = "menu",

    [Parameter(Position = 1)]
    [ValidateRange(1, 500)]
    [int]$Tail = 40
)

$ErrorActionPreference = "Stop"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[Console]::InputEncoding = $Utf8NoBom
[Console]::OutputEncoding = $Utf8NoBom
$OutputEncoding = $Utf8NoBom
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Harness = Join-Path $PSScriptRoot "harness.ps1"
$RunRoot = Join-Path $RepoRoot "var\run"
$LogRoot = Join-Path $RepoRoot "var\logs"
$HeartbeatPath = Join-Path $RunRoot "sync-worker.heartbeat.json"
$WebWatchdogHeartbeatPath = Join-Path $RunRoot "web-watchdog.heartbeat.json"
$ServiceNames = @("api", "worker", "web")
$AuxiliaryServiceNames = @("web-watchdog")

try {
    $Host.UI.RawUI.WindowTitle = "九章智研 - 服务控制台"
}
catch {
    # 某些非交互宿主不支持窗口标题，不影响服务操作。
}

function Write-Section {
    param([string]$Title)

    Write-Host ""
    Write-Host ("=" * 72) -ForegroundColor DarkCyan
    Write-Host ("  " + $Title) -ForegroundColor Cyan
    Write-Host ("=" * 72) -ForegroundColor DarkCyan
}

function Invoke-HarnessTask {
    param(
        [Parameter(Mandatory = $true)][string]$Task,
        [switch]$CaptureOutput
    )

    if ($CaptureOutput) {
        $output = @(& powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File $Harness $Task 2>&1)
    }
    else {
        & powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File $Harness $Task
    }
    if ($LASTEXITCODE -ne 0) {
        if ($CaptureOutput -and $output.Count -gt 0) {
            $output | ForEach-Object { Write-Host ([string]$_) }
        }
        throw "HARNESS 任务 $Task 执行失败，退出码：$LASTEXITCODE"
    }
    if ($CaptureOutput) {
        return $output
    }
}

function Get-HarnessServiceStatus {
    $output = @(Invoke-HarnessTask -Task "dev-status" -CaptureOutput)
    $payload = ($output | ForEach-Object { [string]$_ }) -join [Environment]::NewLine
    try {
        $parsed = $payload | ConvertFrom-Json
        return @($parsed | ForEach-Object { $_ })
    }
    catch {
        if ($payload) {
            Write-Host $payload
        }
        throw "HARNESS 状态结果无法解析：$($_.Exception.Message)"
    }
}

function Get-ServiceDisplayName {
    param([Parameter(Mandatory = $true)][string]$Service)

    switch ($Service) {
        "api" { return "后端 API" }
        "worker" { return "同步 Worker" }
        "web" { return "前端 Web" }
        "web-watchdog" { return "Web 有限自愈" }
        default { return $Service }
    }
}

function Show-ServiceSummary {
    Write-Section "服务运行总览"
    $statuses = @(Get-HarnessServiceStatus)
    foreach ($status in $statuses) {
        $name = Get-ServiceDisplayName -Service ([string]$status.service)
        $port = if ($null -eq $status.port) { "无端口" } else { "端口 $($status.port)" }
        if ($status.healthy) {
            Write-Host ("[正常] {0} · PID {1} · {2}" -f $name, $status.managed_pid, $port) -ForegroundColor Green
        }
        elseif ($status.process_alive) {
            Write-Host ("[异常] {0} · PID {1} · {2} · 进程存在但健康门禁未通过" -f $name, $status.managed_pid, $port) -ForegroundColor Red
        }
        else {
            Write-Host ("[停止] {0} · {1}" -f $name, $port) -ForegroundColor Yellow
        }
    }

    return $statuses
}

function Show-NextSteps {
    param([int]$ElapsedMilliseconds)

    Write-Host ""
    Write-Host ("服务已就绪 · 用时 {0:N1} 秒" -f ($ElapsedMilliseconds / 1000)) -ForegroundColor Green
    Write-Host "访问地址：http://localhost:3000" -ForegroundColor Cyan
    Write-Host "状态检查：start2026.cmd status" -ForegroundColor DarkGray
    Write-Host "故障日志：start2026.cmd logs 80" -ForegroundColor DarkGray
}

function Test-Endpoint {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Url
    )

    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5
        $watch.Stop()
        [pscustomobject]@{
            Name = $Name
            Healthy = $response.StatusCode -ge 200 -and $response.StatusCode -lt 400
            StatusCode = [int]$response.StatusCode
            Milliseconds = [int]$watch.ElapsedMilliseconds
            Url = $Url
            Error = ""
        }
    }
    catch {
        $watch.Stop()
        [pscustomobject]@{
            Name = $Name
            Healthy = $false
            StatusCode = 0
            Milliseconds = [int]$watch.ElapsedMilliseconds
            Url = $Url
            Error = $_.Exception.Message
        }
    }
}

function Get-WorkerHealth {
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $runFile = Join-Path $RunRoot "worker.json"
        if (-not (Test-Path -LiteralPath $runFile)) {
            throw "受管进程未启动"
        }
        $metadata = Get-Content -LiteralPath $runFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not (Get-ProcessAlive -ProcessId $metadata.pid)) {
            throw "受管进程不存在"
        }
        if (-not (Test-Path -LiteralPath $HeartbeatPath)) {
            throw "心跳文件尚未生成"
        }
        $payload = Get-Content -LiteralPath $HeartbeatPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $updatedAt = [DateTimeOffset]::Parse([string]$payload.updated_at).ToUniversalTime()
        $ageSeconds = [Math]::Max(0, [int]([DateTimeOffset]::UtcNow - $updatedAt).TotalSeconds)
        $watch.Stop()
        [pscustomobject]@{
            Name = "同步 Worker"
            Healthy = $ageSeconds -le 10
            StatusCode = 0
            Milliseconds = [int]$watch.ElapsedMilliseconds
            Url = $HeartbeatPath
            Error = if ($ageSeconds -le 10) { "" } else { "心跳已超过 10 秒" }
            Detail = ("状态 {0} · 心跳 {1} 秒前" -f $payload.state, $ageSeconds)
        }
    }
    catch {
        $watch.Stop()
        [pscustomobject]@{
            Name = "同步 Worker"
            Healthy = $false
            StatusCode = 0
            Milliseconds = [int]$watch.ElapsedMilliseconds
            Url = $HeartbeatPath
            Error = $_.Exception.Message
            Detail = ""
        }
    }
}

function Get-WebWatchdogHealth {
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $runFile = Join-Path $RunRoot "web-watchdog.json"
        if (-not (Test-Path -LiteralPath $runFile)) {
            throw "受管进程未启动"
        }
        $metadata = Get-Content -LiteralPath $runFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not (Get-ProcessAlive -ProcessId $metadata.pid)) {
            throw "受管进程不存在"
        }
        if (-not (Test-Path -LiteralPath $WebWatchdogHeartbeatPath)) {
            throw "守护心跳文件尚未生成"
        }
        $payload = Get-Content -LiteralPath $WebWatchdogHeartbeatPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $updatedAt = [DateTimeOffset]::Parse([string]$payload.updated_at_utc).ToUniversalTime()
        $ageSeconds = [Math]::Max(0, [int]([DateTimeOffset]::UtcNow - $updatedAt).TotalSeconds)
        $allowedState = @("monitoring", "suspect") -contains [string]$payload.state
        $isHealthy = $ageSeconds -le 12 -and $allowedState
        $watch.Stop()
        [pscustomobject]@{
            Name = "Web 有限自愈"
            Healthy = $isHealthy
            StatusCode = 0
            Milliseconds = [int]$watch.ElapsedMilliseconds
            Url = $WebWatchdogHeartbeatPath
            Error = if ($isHealthy) { "" } else { "守护状态异常或心跳超过 12 秒" }
            Detail = ("状态 {0} · 已用重启 {1}/{2} · 心跳 {3} 秒前" -f $payload.state, $payload.restarts_used, $payload.max_restarts, $ageSeconds)
        }
    }
    catch {
        $watch.Stop()
        [pscustomobject]@{
            Name = "Web 有限自愈"
            Healthy = $false
            StatusCode = 0
            Milliseconds = [int]$watch.ElapsedMilliseconds
            Url = $WebWatchdogHeartbeatPath
            Error = $_.Exception.Message
            Detail = ""
        }
    }
}

function Show-Health {
    Write-Section "服务健康检查"
    $results = @(
        (Test-Endpoint -Name "后端 API" -Url "http://127.0.0.1:8000/ready")
        (Get-WorkerHealth)
        (Test-Endpoint -Name "前端 Web" -Url "http://localhost:3000/")
        (Get-WebWatchdogHealth)
    )

    foreach ($result in $results) {
        if ($result.Healthy) {
            if ($result.Name -in @("同步 Worker", "Web 有限自愈")) {
                Write-Host ("[正常] {0,-12} {1}" -f $result.Name, $result.Detail) -ForegroundColor Green
            }
            else {
                Write-Host ("[正常] {0,-12} HTTP {1} · {2} ms · {3}" -f $result.Name, $result.StatusCode, $result.Milliseconds, $result.Url) -ForegroundColor Green
            }
        }
        else {
            Write-Host ("[异常] {0,-12} {1}" -f $result.Name, $result.Url) -ForegroundColor Red
            Write-Host ("       " + $result.Error) -ForegroundColor DarkRed
        }
    }

    return @($results | Where-Object { -not $_.Healthy }).Count -eq 0
}

function Get-ProcessAlive {
    param([object]$ProcessId)

    if ($null -eq $ProcessId) {
        return $false
    }
    return $null -ne (Get-Process -Id ([int]$ProcessId) -ErrorAction SilentlyContinue)
}

function Test-SafePath {
    param([Parameter(Mandatory = $true)][string]$Path)

    try {
        return Test-Path -LiteralPath $Path -ErrorAction Stop
    }
    catch {
        return $false
    }
}

function Show-FileStatus {
    Write-Section "运行文件与日志状态"
    foreach ($service in @($ServiceNames + $AuxiliaryServiceNames)) {
        $runFile = Join-Path $RunRoot ($service + ".json")
        if (Test-Path -LiteralPath $runFile) {
            try {
                $metadata = Get-Content -LiteralPath $runFile -Raw -Encoding UTF8 | ConvertFrom-Json
                $alive = Get-ProcessAlive -ProcessId $metadata.pid
                $state = if ($alive) { "进程存在" } else { "进程不存在" }
                $color = if ($alive) { "Green" } else { "Yellow" }
                $portText = if ($null -eq $metadata.port) { "无监听端口" } else { "端口 " + $metadata.port }
                Write-Host ("[{0}] PID {1} · {2} · {3}" -f $service.ToUpperInvariant(), $metadata.pid, $portText, $state) -ForegroundColor $color
                Write-Host ("       运行文件：" + $runFile)
                $healthLabel = if ($service -in @("worker", "web-watchdog")) { "心跳文件" } else { "健康地址" }
                Write-Host ("       " + $healthLabel + "：" + $metadata.health_url)
            }
            catch {
                Write-Host ("[{0}] 运行文件无法解析：{1}" -f $service.ToUpperInvariant(), $runFile) -ForegroundColor Red
                Write-Host ("       " + $_.Exception.Message) -ForegroundColor DarkRed
            }
        }
        else {
            Write-Host ("[{0}] 尚无运行文件：{1}" -f $service.ToUpperInvariant(), $runFile) -ForegroundColor Yellow
        }

        if ($service -eq "worker") {
            if (Test-Path -LiteralPath $HeartbeatPath) {
                try {
                    $heartbeat = Get-Content -LiteralPath $HeartbeatPath -Raw -Encoding UTF8 | ConvertFrom-Json
                    Write-Host ("       心跳状态：{0} · 更新于 {1}" -f $heartbeat.state, $heartbeat.updated_at)
                }
                catch {
                    Write-Host ("       心跳文件无法解析：" + $_.Exception.Message) -ForegroundColor Red
                }
            }
            else {
                Write-Host ("       心跳文件尚未生成：" + $HeartbeatPath) -ForegroundColor Yellow
            }
        }
        elseif ($service -eq "web-watchdog") {
            if (Test-Path -LiteralPath $WebWatchdogHeartbeatPath) {
                try {
                    $heartbeat = Get-Content -LiteralPath $WebWatchdogHeartbeatPath -Raw -Encoding UTF8 | ConvertFrom-Json
                    Write-Host ("       守护状态：{0} · 已用重启 {1}/{2} · 更新于 {3}" -f $heartbeat.state, $heartbeat.restarts_used, $heartbeat.max_restarts, $heartbeat.updated_at_utc)
                }
                catch {
                    Write-Host ("       守护心跳无法解析：" + $_.Exception.Message) -ForegroundColor Red
                }
            }
        }
        elseif ($service -eq "web") {
            $webProcessHeartbeat = Join-Path $RunRoot "web-process.heartbeat.json"
            $webExitRecord = Join-Path $RunRoot "web.last-exit.json"
            if (Test-Path -LiteralPath $webProcessHeartbeat) {
                try {
                    $heartbeat = Get-Content -LiteralPath $webProcessHeartbeat -Raw -Encoding UTF8 | ConvertFrom-Json
                    Write-Host ("       Node心跳：{0} · 子进程PID {1} · 更新于 {2}" -f $heartbeat.state, $heartbeat.child_pid, $heartbeat.updated_at_utc)
                }
                catch {
                    Write-Host ("       Node心跳无法解析：" + $_.Exception.Message) -ForegroundColor Red
                }
            }
            if (Test-Path -LiteralPath $webExitRecord) {
                try {
                    $exitRecord = Get-Content -LiteralPath $webExitRecord -Raw -Encoding UTF8 | ConvertFrom-Json
                    Write-Host ("       最近退出：{0} · 退出码 {1} · 原因 {2}" -f $exitRecord.exited_at_utc, $exitRecord.exit_code, $exitRecord.reason) -ForegroundColor Yellow
                }
                catch {
                    Write-Host ("       最近退出记录无法解析：" + $_.Exception.Message) -ForegroundColor Red
                }
            }
        }

        foreach ($stream in @("stdout", "stderr")) {
            $logFile = Join-Path $LogRoot ("{0}.{1}.log" -f $service, $stream)
            if (Test-Path -LiteralPath $logFile) {
                $item = Get-Item -LiteralPath $logFile
                Write-Host ("       {0,-6}：{1:N0} 字节 · 更新于 {2:yyyy-MM-dd HH:mm:ss}" -f $stream, $item.Length, $item.LastWriteTime)
            }
            else {
                Write-Host ("       {0,-6}：尚未生成" -f $stream) -ForegroundColor DarkGray
            }
        }
    }
}

function Show-Logs {
    param([int]$LineCount)

    Write-Section ("最近日志（每个文件最多 {0} 行）" -f $LineCount)
    foreach ($service in @($ServiceNames + $AuxiliaryServiceNames)) {
        foreach ($stream in @("stderr", "stdout")) {
            $logFile = Join-Path $LogRoot ("{0}.{1}.log" -f $service, $stream)
            Write-Host ""
            Write-Host ("--- {0}.{1} ---" -f $service, $stream) -ForegroundColor Yellow
            if (Test-Path -LiteralPath $logFile) {
                $lines = @(Get-Content -LiteralPath $logFile -Encoding UTF8 -Tail $LineCount)
                if ($lines.Count -eq 0) {
                    Write-Host "（日志为空）" -ForegroundColor DarkGray
                }
                else {
                    $lines | ForEach-Object { Write-Host $_ }
                }
            }
            else {
                Write-Host "（文件尚未生成）" -ForegroundColor DarkGray
            }
        }
    }
}

function Show-Status {
    $statuses = @(Show-ServiceSummary)
    $healthy = Show-Health
    Write-Host ""
    Write-Host "详细 PID、心跳和日志文件：start2026.cmd files" -ForegroundColor DarkGray
    Write-Host "最近日志：start2026.cmd logs 80" -ForegroundColor DarkGray
    if (-not $healthy -or @($statuses | Where-Object { -not $_.healthy }).Count -gt 0) {
        throw "至少一个受管服务不健康"
    }
}

function Start-Services {
    Write-Section "启动九章智研服务"
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    Invoke-HarnessTask -Task "dev-start"
    if (-not (Show-Health)) {
        throw "启动后健康检查未全部通过"
    }
    $watch.Stop()
    Show-NextSteps -ElapsedMilliseconds ([int]$watch.ElapsedMilliseconds)
}

function Stop-Services {
    Write-Section "停止九章智研服务"
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    Invoke-HarnessTask -Task "dev-stop"
    $watch.Stop()
    [void](Show-ServiceSummary)
    Write-Host ""
    Write-Host ("服务已停止 · 用时 {0:N1} 秒" -f ($watch.ElapsedMilliseconds / 1000)) -ForegroundColor Green
}

function Restart-Services {
    Write-Section "重启九章智研服务"
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    Invoke-HarnessTask -Task "dev-stop"
    Invoke-HarnessTask -Task "dev-start"
    if (-not (Show-Health)) {
        throw "重启后健康检查未全部通过"
    }
    $watch.Stop()
    Show-NextSteps -ElapsedMilliseconds ([int]$watch.ElapsedMilliseconds)
}

function Show-Doctor {
    Write-Section "运行环境诊断（只读）"
    $node = "C:\Program Files\nodejs\node.exe"
    $python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    $vinext = Join-Path $RepoRoot "apps\web\node_modules\vinext\dist\cli.js"
    $config = Join-Path $RepoRoot "var\config\bootstrap-config.json"
    $checks = @(
        [pscustomobject]@{ Name = "HARNESS"; Passed = Test-SafePath -Path $Harness; Detail = $Harness; Required = $true },
        [pscustomobject]@{ Name = "Python 虚拟环境"; Passed = Test-SafePath -Path $python; Detail = $python; Required = $true },
        [pscustomobject]@{ Name = "Node.js"; Passed = Test-SafePath -Path $node; Detail = $node; Required = $true },
        [pscustomobject]@{ Name = "Vinext 前端运行时"; Passed = Test-SafePath -Path $vinext; Detail = $vinext; Required = $true },
        [pscustomobject]@{ Name = "加密引导配置"; Passed = Test-SafePath -Path $config; Detail = $config; Required = $false },
        [pscustomobject]@{ Name = "UTF-8 输出"; Passed = $OutputEncoding.WebName -eq "utf-8"; Detail = $OutputEncoding.WebName; Required = $true }
    )

    foreach ($check in $checks) {
        if ($check.Passed) {
            Write-Host ("[通过] {0,-20} {1}" -f $check.Name, $check.Detail) -ForegroundColor Green
        }
        elseif (-not $check.Required) {
            Write-Host ("[警告] {0,-20} {1}（不存在或当前上下文无权读取）" -f $check.Name, $check.Detail) -ForegroundColor Yellow
        }
        else {
            Write-Host ("[失败] {0,-20} {1}" -f $check.Name, $check.Detail) -ForegroundColor Red
        }
    }

    try {
        $driveRoot = [System.IO.Path]::GetPathRoot($RepoRoot)
        $drive = [System.IO.DriveInfo]::new($driveRoot)
        if (-not $drive.IsReady) {
            throw "磁盘尚未就绪"
        }
        Write-Host ("[信息] 项目磁盘可用空间    {0:N2} GiB" -f ($drive.AvailableFreeSpace / 1GB)) -ForegroundColor Cyan
    }
    catch {
        Write-Host ("[警告] 无法读取磁盘空间：" + $_.Exception.Message) -ForegroundColor Yellow
    }

    $logBytes = 0
    if (Test-Path -LiteralPath $LogRoot) {
        $logBytes = (Get-ChildItem -LiteralPath $LogRoot -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
    }
    Write-Host ("[信息] 当前日志总量        {0:N2} MiB" -f ($logBytes / 1MB)) -ForegroundColor Cyan

    if (@($checks | Where-Object { $_.Required -and -not $_.Passed }).Count -gt 0) {
        throw "运行环境存在必需项缺失"
    }
    Write-Host ""
    Write-Host "环境必需项齐全。服务是否在线请执行 start2026 health。" -ForegroundColor Green
}

function Invoke-QualityCheck {
    Write-Section "工程质量检查"
    Invoke-HarnessTask -Task "check"
    Write-Host "HARNESS check 已通过。" -ForegroundColor Green
}

function Open-WebApplication {
    Write-Section "打开九章智研"
    $web = Test-Endpoint -Name "前端 Web" -Url "http://localhost:3000/"
    if (-not $web.Healthy) {
        throw "前端尚未健康，请先执行 start2026 start"
    }
    Start-Process "http://localhost:3000"
    Write-Host "已在默认浏览器打开 http://localhost:3000" -ForegroundColor Green
}

function Show-Help {
    Write-Section "start2026 使用说明"
    Write-Host "双击 start2026.cmd 可进入中文菜单。"
    Write-Host "也可以在命令行直接执行："
    Write-Host "  .\start2026.cmd start       启动 API、Worker、Web 和有限自愈守护"
    Write-Host "  .\start2026.cmd stop        停止全部受管服务"
    Write-Host "  .\start2026.cmd restart     重启全部受管服务"
    Write-Host "  .\start2026.cmd status      查看一屏运行总览与健康延迟"
    Write-Host "  .\start2026.cmd health      检查四个受管服务的健康状态"
    Write-Host "  .\start2026.cmd files       查看详细 PID、心跳与日志文件"
    Write-Host "  .\start2026.cmd logs 80     每个服务日志显示最后 80 行"
    Write-Host "  .\start2026.cmd doctor      只读检查运行环境和必需文件"
    Write-Host "  .\start2026.cmd check       执行 lint、类型检查、ruff 和 mypy"
    Write-Host "  .\start2026.cmd open        在默认浏览器打开系统"
    Write-Host ""
    Write-Host "便捷别名：up=start、down=stop、ps=status、tail=logs、diag=doctor。" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "命令模式返回可用的进程退出码；任一受管服务不健康时 health/status 返回失败。" -ForegroundColor DarkGray
}

function Invoke-Action {
    param([string]$SelectedAction)

    switch ($SelectedAction) {
        "start" { Start-Services }
        "stop" { Stop-Services }
        "restart" { Restart-Services }
        "status" { Show-Status }
        "health" {
            if (-not (Show-Health)) {
                throw "至少一个受管服务不健康"
            }
        }
        "files" { Show-FileStatus }
        "logs" { Show-Logs -LineCount $Tail }
        "doctor" { Show-Doctor }
        "check" { Invoke-QualityCheck }
        "open" { Open-WebApplication }
        "help" { Show-Help }
        default { throw "不支持的操作：$SelectedAction" }
    }
}

function Show-Menu {
    while ($true) {
        Clear-Host
        Write-Host ""
        Write-Host "  九章智研 · 前后端服务控制台" -ForegroundColor Cyan
        Write-Host "  项目目录：$RepoRoot" -ForegroundColor DarkGray
        Write-Host ""
        Write-Host "  [1] 启动前后端服务"
        Write-Host "  [2] 停止前后端服务"
        Write-Host "  [3] 重启前后端服务"
        Write-Host "  [4] 查看完整运行状态"
        Write-Host "  [5] 检查前后端健康状态"
        Write-Host "  [6] 查看运行文件与日志状态"
        Write-Host "  [7] 查看最近日志"
        Write-Host "  [8] 运行环境诊断"
        Write-Host "  [9] 工程质量检查"
        Write-Host "  [10] 在浏览器打开系统"
        Write-Host "  [11] 使用说明"
        Write-Host "  [0] 退出"
        Write-Host ""
        $choice = Read-Host "请选择"

        if ($choice -eq "0") {
            return
        }

        $selected = switch ($choice) {
            "1" { "start" }
            "2" { "stop" }
            "3" { "restart" }
            "4" { "status" }
            "5" { "health" }
            "6" { "files" }
            "7" { "logs" }
            "8" { "doctor" }
            "9" { "check" }
            "10" { "open" }
            "11" { "help" }
            default { "" }
        }

        if (-not $selected) {
            Write-Host "无效选项，请重新输入。" -ForegroundColor Yellow
        }
        else {
            try {
                if ($selected -in @("stop", "restart")) {
                    $verb = if ($selected -eq "stop") { "停止" } else { "重启" }
                    $confirmation = Read-Host ("即将{0} API、同步 Worker 和 Web，请输入 YES 确认" -f $verb)
                    if ($confirmation -ne "YES") {
                        Write-Host "操作已取消。" -ForegroundColor Yellow
                        Write-Host ""
                        [void](Read-Host "按 Enter 返回菜单")
                        continue
                    }
                }
                Invoke-Action -SelectedAction $selected
            }
            catch {
                Write-Host ""
                Write-Host ("执行失败：" + $_.Exception.Message) -ForegroundColor Red
            }
        }
        Write-Host ""
        [void](Read-Host "按 Enter 返回菜单")
    }
}

try {
    if ($Action -eq "menu") {
        Show-Menu
    }
    else {
        Invoke-Action -SelectedAction $Action
    }
    exit 0
}
catch {
    Write-Host ("执行失败：" + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
