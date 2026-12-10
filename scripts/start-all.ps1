<#
  Starts the whole GovBot flow with YOUR real configuration (each service reads its own .env):
    LLM service  :8010   (CoreGovBotLlm_Service)
    Gateway      :8100   (this repo, uses data\gateway.db)
    Mock app     :8000   (app)
  Each one opens in its own window so you can read its log. Close the window (or run with -Stop) to stop it.

    powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1          # start all three
    powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1 -Stop    # stop whatever listens on those ports

  Folders default to the siblings of this repo (C:\test\1jack\...). Override with -Core and -App if yours differ.
#>
param(
  [switch]$Stop,
  [string]$Core = (Join-Path (Split-Path -Parent $PSScriptRoot | Split-Path -Parent) 'CoreGovBotLlm_Service'),
  [string]$App  = (Join-Path (Split-Path -Parent $PSScriptRoot | Split-Path -Parent) 'app')
)
$GB = Split-Path -Parent $PSScriptRoot
$services = @(
  @{ Name = 'LLM service'; Port = 8010; Dir = $Core; Args = '-m uvicorn govbot.app:app --port 8010'; Health = 'http://127.0.0.1:8010/health' },
  @{ Name = 'Gateway';     Port = 8100; Dir = $GB;   Args = '-m govbot.gateway serve --port 8100';  Health = 'http://127.0.0.1:8100/healthz' },
  @{ Name = 'Mock app';    Port = 8000; Dir = $App;  Args = '-m uvicorn backend.main:app --port 8000'; Health = 'http://127.0.0.1:8000/api/govbot/status' }
)

function Stop-Port($port) {
  Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

if ($Stop) {
  foreach ($s in $services) { Stop-Port $s.Port; Write-Host ("stopped {0} (:{1})" -f $s.Name, $s.Port) }
  return
}

foreach ($s in $services) {
  $py = Join-Path $s.Dir '.venv\Scripts\python.exe'
  if (-not (Test-Path $py)) { Write-Host ("!! {0}: {1} not found. Create its virtualenv first (see README)." -f $s.Name, $py) -ForegroundColor Red; exit 1 }
  if (-not (Test-Path (Join-Path $s.Dir '.env'))) { Write-Host ("!! warning: {0}\.env not found, the service may refuse to start" -f $s.Dir) -ForegroundColor Yellow }
}

foreach ($s in $services) {
  $up = $false
  try { Invoke-WebRequest -Uri $s.Health -UseBasicParsing -TimeoutSec 2 | Out-Null; $up = $true } catch {}
  if ($up) { Write-Host ("{0} is already running on :{1}, leaving it alone" -f $s.Name, $s.Port); continue }

  $py = Join-Path $s.Dir '.venv\Scripts\python.exe'
  $cmd = "`$host.UI.RawUI.WindowTitle = '{0} :{1}'; `$env:PYTHONIOENCODING = 'utf-8'; Set-Location '{2}'; & '{3}' {4}" -f $s.Name, $s.Port, $s.Dir, $py, $s.Args
  Start-Process powershell -ArgumentList '-NoExit', '-NoProfile', '-Command', $cmd | Out-Null

  $ok = $false
  foreach ($i in 1..40) {
    Start-Sleep -Milliseconds 500
    try { Invoke-WebRequest -Uri $s.Health -UseBasicParsing -TimeoutSec 2 | Out-Null; $ok = $true; break } catch {}
  }
  if ($ok) { Write-Host ("OK  {0} :{1}" -f $s.Name, $s.Port) -ForegroundColor Green }
  else { Write-Host ("!!  {0} did not come up on :{1}. Read its window for the error." -f $s.Name, $s.Port) -ForegroundColor Red; exit 1 }
}

Write-Host ''
Write-Host 'Open http://localhost:8000 (not 127.0.0.1 vs localhost mixed: use one of the origins your tenant allows).'
Write-Host 'Stop everything:  powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1 -Stop'
