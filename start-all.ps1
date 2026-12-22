$ErrorActionPreference = 'Stop'
Write-Host 'QuantPilot AI 2.1 本地开发'

# 两个端口都能绑定后才启动，避免前端误连其他服务。
foreach ($port in 8000, 5173) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
    } catch [System.Net.Sockets.SocketException] {
        Write-Warning "127.0.0.1:$port 已被占用或无法绑定。请检查现有服务，本次未启动任何进程。"
        exit 1
    } finally {
        $listener.Stop()
    }
}

$backendDir = Join-Path $PSScriptRoot 'backend'
$frontendDir = Join-Path $PSScriptRoot 'frontend'
$python = Join-Path $backendDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
}
$npm = (Get-Command npm.cmd -CommandType Application | Select-Object -First 1).Source

Write-Host '正在启动后端 http://127.0.0.1:8000 和 Vite http://127.0.0.1:5173/ ，按 Ctrl+C 停止。'
$jobs = @()
try {
    $jobs += Start-Job -ScriptBlock {
        Set-Location -LiteralPath $using:backendDir -ErrorAction Stop
        $env:ENABLE_SCHEDULER = 'false'
        $env:RUNTIME_MODE = 'local_research'
        & $using:python -m uvicorn main:app --host 127.0.0.1 --port 8000
        if ($LASTEXITCODE) { throw "后端启动或运行失败，退出码 $LASTEXITCODE" }
    }
    $jobs += Start-Job -ScriptBlock {
        Set-Location -LiteralPath $using:frontendDir -ErrorAction Stop
        & $using:npm run dev
        if ($LASTEXITCODE) { throw "Vite 启动或运行失败，退出码 $LASTEXITCODE" }
    }
    do {
        $finished = Wait-Job -Job $jobs -Any -Timeout 1
        Receive-Job -Job $jobs -ErrorAction Continue
    } until ($finished)
    if ($finished.State -eq 'Failed') { exit 1 }
} finally {
    # 只清理本次启动的任务。
    if ($jobs.Count) { Remove-Job -Job $jobs -Force }
}
