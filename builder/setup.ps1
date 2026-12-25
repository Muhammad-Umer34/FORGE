# One-time setup of the builder on this machine. Run from the builder folder:  .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "1/4  Python environment" -ForegroundColor Cyan
if (-not (Test-Path .venv)) { python -m venv .venv }
& .venv\Scripts\python.exe -m pip install -q -r requirements.txt

Write-Host "2/4  Packages for the sites the builder makes" -ForegroundColor Cyan
npm install --no-audit --no-fund --prefix templates\react-vite-tailwind

Write-Host "3/4  Packages for the studio" -ForegroundColor Cyan
npm install --no-audit --no-fund --prefix app

Write-Host "4/4  Settings" -ForegroundColor Cyan
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$hasKey = (Select-String -Path .env, ..\.env -Pattern '^OPENROUTER_API_KEY=.+' -ErrorAction SilentlyContinue)
if ($hasKey) { Write-Host "Done. Start it with  .\start.ps1" -ForegroundColor Green }
else { Write-Host "Almost done: open builder\.env, put your key after OPENROUTER_API_KEY= , then run  .\start.ps1" -ForegroundColor Yellow }
