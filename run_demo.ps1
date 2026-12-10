$ErrorActionPreference = "Stop"

$projectRoot = $PSScriptRoot
$demoDatabase = Join-Path $projectRoot "data\ashloop_demo.db"
$python = if (Test-Path (Join-Path $projectRoot ".venv\Scripts\python.exe")) {
    Join-Path $projectRoot ".venv\Scripts\python.exe"
} else {
    (Get-Command python -ErrorAction Stop).Source
}
New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot "data") | Out-Null

# Both the seeder and Streamlit use the same isolated demo database. The
# regular data\ashloop.db remains untouched.
$env:ASHLOOP_DEMO_DB_PATH = $demoDatabase
$env:ASHLOOP_DB_PATH = $demoDatabase

Push-Location $projectRoot
try {
    & $python seed_demo_data.py
    if ($LASTEXITCODE -ne 0) {
        throw "Demo data seeding failed with exit code $LASTEXITCODE."
    }

    & $python -m streamlit run app.py
    if ($LASTEXITCODE -ne 0) {
        throw "Streamlit exited with code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}
