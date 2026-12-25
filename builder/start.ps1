# Start the builder: the API, the preview server and the studio. Run from the builder folder:  .\start.ps1
# Stop it with Ctrl+C in this window.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv) -or -not (Test-Path app\node_modules)) { Write-Host "Run .\setup.ps1 first." -ForegroundColor Yellow; exit 1 }

# Sites with a database need the local check database; start it when Docker has it (see README, "Sites with data").
if (Get-Command docker -ErrorAction SilentlyContinue) { docker start builder-pg 2>$null | Out-Null }

$api = Start-Process -FilePath .venv\Scripts\python.exe -ArgumentList "serve.py" -NoNewWindow -PassThru
try {
    Write-Host "`nOpen  http://localhost:3000  in your browser.`n" -ForegroundColor Green
    npm run dev --prefix app
} finally {
    Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue
}
