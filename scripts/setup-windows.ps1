<#
.SYNOPSIS
  One-time setup helper for running the Arena Windows Agent on a real
  Windows 11 machine/VM (interactive user session).

.DESCRIPTION
  * Verifies Python >= 3.10 is available (py launcher or python).
  * Optionally generates certificates with scripts/generate_certs.py.
  * Optionally opens the Windows Firewall for the agent port, restricted to
    a single remote IP (the Linux agent host) on a private network.
  * Optionally registers a Scheduled Task (at logon, interactive session --
    required for screenshot/clipboard actions) that starts the agent.

  This script never downloads Windows, never bypasses activation/TPM, and
  never enables arbitrary PowerShell execution in the agent.

.EXAMPLE
  .\scripts\setup-windows.ps1 -GenerateCerts

.EXAMPLE
  .\scripts\setup-windows.ps1 -BindAddress 192.168.56.10 -OpenFirewall -RemoteAddress 192.168.56.1 -InstallStartupTask
#>
[CmdletBinding()]
param(
    [string]$BindAddress = "127.0.0.1",
    [int]$Port = 8443,
    [string]$CertDir = "$env:LOCALAPPDATA\ArenaWindowsAgent\certs",
    [string]$TokenFile = "$env:LOCALAPPDATA\ArenaWindowsAgent\token.txt",
    [string]$AuditLog = "$env:LOCALAPPDATA\ArenaWindowsAgent\audit.jsonl",
    [string]$RemoteAddress = "",
    [string]$ServerSan = "",
    [string]$OpenSslPath = "",
    [switch]$GenerateCerts,
    [switch]$OpenFirewall,
    [switch]$InstallStartupTask,
    [switch]$ForceCerts
)
# Notes:
#  * -OpenFirewall requires an ELEVATED PowerShell session.
#  * -ServerSan is forwarded to generate_certs.py, e.g. -ServerSan "IP:192.168.56.10"
#    when the Linux agent reaches this VM at that IP (required for TLS hostname checks).

$ErrorActionPreference = "Stop"

function Resolve-Python {
    foreach ($candidate in @("py", "python")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $cmd) {
            if ($candidate -eq "py") {
                & py -3 --version *> $null
                if ($LASTEXITCODE -eq 0) { return { & py -3 @args } }
            } else {
                & python --version *> $null
                if ($LASTEXITCODE -eq 0) { return { & python @args } }
            }
        }
    }
    return $null
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Resolve-Python
if ($null -eq $python) {
    Write-Host "Python 3.10+ not found. Install it (winget install Python.Python.3.12) and re-run." -ForegroundColor Red
    exit 1
}
$pyVersion = & $python --version
Write-Host "Using $pyVersion"

if ($GenerateCerts) {
    $genArgs = @("$repoRoot\scripts\generate_certs.py", "--out", $CertDir)
    if ($ForceCerts) { $genArgs += "--force" }
    if ($ServerSan) { $genArgs += @("--server-san", $ServerSan) }
    if ($OpenSslPath) { $genArgs += @("--openssl", $OpenSslPath) }
    & $python @genArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Copy-Item "$CertDir\token.txt" $TokenFile -Force
    Write-Host "Token copied to $TokenFile (keep it secret; the Linux side needs the same value)."
    Write-Host "Copy client.crt/client.key + ca.crt to the Linux agent. Keep ca.key offline."
}

if ($OpenFirewall) {
    if ($BindAddress -eq "127.0.0.1") {
        Write-Host "BindAddress is loopback; no firewall rule needed." -ForegroundColor Yellow
    } elseif (-not $RemoteAddress) {
        Write-Error "OpenFirewall requires -RemoteAddress <Linux agent IP> so the port is not exposed to everyone."
    } else {
        $ruleName = "ArenaWindowsAgent-$Port"
        Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP `
            -LocalPort $Port -RemoteAddress $RemoteAddress -Profile Private `
            -Action Allow -Description "Arena Windows Agent (mTLS), restricted to $RemoteAddress" | Out-Null
        Write-Host "Firewall rule '$ruleName' created: TCP $Port from $RemoteAddress (Private profile only)."
    }
}

if ($InstallStartupTask) {
    # Fail fast instead of registering a task that would fail at every logon.
    foreach ($required in @(
        (Join-Path $CertDir "server.crt"), (Join-Path $CertDir "server.key"),
        (Join-Path $CertDir "ca.crt"), $TokenFile)) {
        if (-not (Test-Path $required)) {
            Write-Error "Missing $required - run with -GenerateCerts first (and copy the token file if you generated certs elsewhere)."
        }
    }
    $taskName = "ArenaWindowsAgent"
    $runScript = Join-Path $repoRoot "scripts\run-agent.ps1"
    # Every path is quoted: user-profile paths may contain spaces.
    $schedArgs = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $runScript +
        '" -BindAddress "' + $BindAddress + '" -Port ' + $Port +
        ' -CertDir "' + $CertDir + '" -TokenFile "' + $TokenFile +
        '" -AuditLog "' + $AuditLog + '" -RepoRoot "' + $repoRoot + '"'
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $schedArgs
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    # Interactive token is required for screenshot/clipboard (Session 0 has no desktop).
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Force | Out-Null
    Write-Host "Scheduled task '$taskName' registered (at logon, interactive session)."
}

Write-Host ""
Write-Host "Manual start (foreground, for testing):"
Write-Host "  powershell -ExecutionPolicy Bypass -File `"$repoRoot\scripts\run-agent.ps1`" -BindAddress $BindAddress -Port $Port -CertDir `"$CertDir`" -TokenFile `"$TokenFile`" -AuditLog `"$AuditLog`""
