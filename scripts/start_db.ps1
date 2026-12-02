# Start the AdventureWorks SQL Server container and keep WSL running.
# WSL shuts down when nothing is attached to it, which stops Docker and SQL Server.
# This starts a hidden keep-alive process; close it with: wsl --terminate Ubuntu
#
#   powershell -ExecutionPolicy Bypass -File scripts\start_db.ps1

$keepAlive = Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" |
    Where-Object { $_.CommandLine -like '*sleep infinity*' }
if (-not $keepAlive) {
    Start-Process wsl.exe -ArgumentList '-d', 'Ubuntu', '--exec', 'sleep', 'infinity' -WindowStyle Hidden
}

wsl -d Ubuntu -- docker start aw-mssql | Out-Null
for ($i = 0; $i -lt 30; $i++) {
    if ((Test-NetConnection localhost -Port 1433 -WarningAction SilentlyContinue).TcpTestSucceeded) {
        Write-Host "SQL Server is up on localhost:1433"
        exit 0
    }
    Start-Sleep -Seconds 2
}
Write-Host "SQL Server did not come up; check: wsl -d Ubuntu -- docker logs aw-mssql"
exit 1
