# Example registered script. This file lives on the WINDOWS host inside the
# agent's allowed-scripts directory and can be invoked (by name only) through
# the `run_script` action. It is never executed by the fake/Linux backend.
$os = Get-CimInstance Win32_OperatingSystem
[PSCustomObject]@{
    Hostname = $env:COMPUTERNAME
    User     = $env:USERNAME
    Caption  = $os.Caption
    Version  = $os.Version
    Build    = $os.BuildNumber
    Time     = (Get-Date).ToString('o')
} | ConvertTo-Json -Compress
