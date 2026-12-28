<#
.SYNOPSIS
  Start the Arena Windows Agent on this (Windows) host with the real backend.
  Must run in the logged-on interactive session for screenshot/clipboard.
#>
[CmdletBinding()]
param(
    [string]$BindAddress = "127.0.0.1",
    [int]$Port = 8443,
    [string]$CertDir = "$env:LOCALAPPDATA\ArenaWindowsAgent\certs",
    [string]$TokenFile = "$env:LOCALAPPDATA\ArenaWindowsAgent\token.txt",
    [string]$AuditLog = "$env:LOCALAPPDATA\ArenaWindowsAgent\audit.jsonl",
    [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
    [switch]$AllowArbitraryPowerShell
)

$ErrorActionPreference = "Stop"
Set-Location $RepoRoot

$pythonCmd = Get-Command py -ErrorAction SilentlyContinue
$usePyLauncher = ($null -ne $pythonCmd)

$serverCert = Join-Path $CertDir "server.crt"
$serverKey  = Join-Path $CertDir "server.key"
$caFile     = Join-Path $CertDir "ca.crt"
foreach ($f in @($serverCert, $serverKey, $caFile, $TokenFile)) {
    if (-not (Test-Path $f)) { Write-Error "Missing required file: $f (run setup-windows.ps1 -GenerateCerts first)." }
}

$agentArgs = @(
    "-m", "windows_agent",
    "--host", $BindAddress,
    "--port", "$Port",
    "--cert", $serverCert,
    "--key", $serverKey,
    "--client-ca", $caFile,
    "--token-file", $TokenFile,
    "--backend", "windows",
    "--scripts-dir", (Join-Path $RepoRoot "allowed_scripts"),
    "--audit-log", $AuditLog
)
if ($AllowArbitraryPowerShell) { $agentArgs += "--allow-arbitrary-powershell" }

if ($usePyLauncher) {
    & py -3 @agentArgs
} else {
    & python @agentArgs
}
exit $LASTEXITCODE
