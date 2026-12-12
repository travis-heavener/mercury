# Collect socket resource diagnostics without changing test outcome
$ErrorActionPreference = 'Continue'

Write-Host "=== Windows socket snapshot $(Get-Date -Format o) ==="
Write-Host '=== Windows TCP port ranges ==='
netsh int ipv4 show dynamicport tcp
netsh int ipv6 show dynamicport tcp
netsh int ipv4 show excludedportrange tcp
netsh int ipv6 show excludedportrange tcp

Write-Host '=== TCP connection counts by state ==='
$connections = @(Get-NetTCPConnection -ErrorAction Continue)
$connections | Group-Object State | Sort-Object Count -Descending |
    Format-Table Name, Count -AutoSize

Write-Host '=== TCP connection counts by state and owning process ==='
$connections | Group-Object State, OwningProcess | Sort-Object Count -Descending |
    Select-Object -First 30 Name, Count | Format-Table -AutoSize

Write-Host '=== Loopback connections by remote port and state ==='
$connections | Where-Object { $_.RemoteAddress -in @('127.0.0.1', '127.0.0.2', '::1') } |
    Group-Object RemotePort, State | Sort-Object Count -Descending |
    Select-Object -First 30 Name, Count | Format-Table -AutoSize

Write-Host '=== TCP resource events in the last hour ==='
Get-WinEvent -FilterHashtable @{
    LogName = 'System'
    Id = 4227, 4231
    StartTime = (Get-Date).AddHours(-1)
} -ErrorAction SilentlyContinue | Select-Object TimeCreated, Id, ProviderName, Message |
    Format-List

Write-Host '=== Available memory ==='
Get-CimInstance Win32_OperatingSystem -ErrorAction Continue |
    Select-Object FreePhysicalMemory, TotalVisibleMemorySize, FreeVirtualMemory, TotalVirtualMemorySize |
    Format-List

Write-Host '=== Processes by handle count ==='
Get-Process -ErrorAction Continue | Sort-Object HandleCount -Descending |
    Select-Object -First 20 ProcessName, Id, HandleCount, WorkingSet64 | Format-Table -AutoSize
