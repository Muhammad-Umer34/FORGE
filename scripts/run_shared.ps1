# Starts everything friends need and keeps it running: studio (3000), backend (8000), tunnel (scripts/share.py),
# and sets FRONTEND_URL to the new tunnel address. Meant to run as a Windows scheduled task (task "FORGE-share"),
# so it does not die when the Claude app restarts (D-274). Logs: %TEMP%\forge-share\.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$log = Join-Path $env:TEMP "forge-share"; New-Item -ItemType Directory -Force $log | Out-Null
$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
$py = Join-Path $root ".venv\Scripts\python.exe"

Start-Process cmd -ArgumentList "/c","npm run dev" -WorkingDirectory (Join-Path $root "frontend") -WindowStyle Hidden `
  -RedirectStandardOutput "$log\studio.log" -RedirectStandardError "$log\studio.err"
$share = Start-Process $py -ArgumentList "-u","scripts\share.py" -WorkingDirectory $root -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput "$log\share.log" -RedirectStandardError "$log\share.err"
$url = $null
for ($i = 0; $i -lt 60 -and -not $url; $i++) {
  Start-Sleep 2
  $m = Select-String -Path "$log\share.log" -Pattern "Share this link:\s+(https://\S+)" -ErrorAction SilentlyContinue
  if ($m) { $url = $m.Matches[0].Groups[1].Value }
}
if (-not $url) { throw "No tunnel address; see $log\share.err" }
$envFile = Join-Path $root ".env"
(Get-Content $envFile) | ForEach-Object { if ($_ -match '^\s*FRONTEND_URL\s*=') { "FRONTEND_URL=$url" } else { $_ } } | Set-Content $envFile -Encoding utf8
Set-Content (Join-Path $log "link.txt") $url
Start-Process $py -ArgumentList "-m","backend.main" -WorkingDirectory $root -WindowStyle Hidden `
  -RedirectStandardOutput "$log\backend.log" -RedirectStandardError "$log\backend.err"
Wait-Process -Id $share.Id   # keeps this task alive while the tunnel runs
