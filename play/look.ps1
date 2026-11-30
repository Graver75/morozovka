# Поднять сервер и игру, если их ещё нет. Второй экземпляр не запускает.
# Если игра уже открыта, только разворачивает свёрнутое окно.
$ErrorActionPreference = "Stop"
$play = $PSScriptRoot
$serverDir = Join-Path $play "server"
$log = Join-Path $serverDir "log.txt"

if (-not ("LookWin" -as [type])) {
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class LookWin {
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
}
"@
}

function Restore-Game([System.Diagnostics.Process]$proc) {
    $h = $proc.MainWindowHandle
    if ($h -eq [IntPtr]::Zero) { return }
    if ([LookWin]::IsIconic($h)) { [void][LookWin]::ShowWindow($h, 9) }
    [void][LookWin]::SetForegroundWindow($h)
}

if (-not (Get-Process omp-server -ErrorAction SilentlyContinue)) {
    Start-Process -FilePath (Join-Path $serverDir "omp-server.exe") -WorkingDirectory $serverDir
    Start-Sleep -Seconds 2
}

$game = @(Get-Process gta_sa -ErrorAction SilentlyContinue)
if ($game.Count -gt 0) {
    Restore-Game $game[0]
    Write-Output "game-already-open"
    exit 0
}

$launchArgs = '-h 127.0.0.1 -p 7777 -n Ilya -g "C:\Program Files (x86)\Rockstar Games\GTA San Andreas"'
Start-Process -FilePath (Join-Path $play "omp-launcher.exe") -ArgumentList $launchArgs -WorkingDirectory $play

$since = Get-Date
$deadline = (Get-Date).AddSeconds(90)
do {
    Start-Sleep -Seconds 2
    if (-not (Test-Path $log)) { continue }
    $hit = Get-Content $log -Tail 30 | Where-Object { $_ -match "has joined" } | Select-Object -Last 1
    if ($hit -match "\[(.+?)\]") {
        $when = [datetimeoffset]::Parse($Matches[1])
        if ($when.LocalDateTime -ge $since.AddSeconds(-3)) {
            $hit
            exit 0
        }
    }
} while ((Get-Date) -lt $deadline)

Write-Output "timeout"
if (Test-Path $log) { Get-Content $log -Tail 8 }
exit 1
