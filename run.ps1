# Запуск «Апертуры» на Windows: создаёт .venv при необходимости,
# ставит зависимости и поднимает сервер на http://127.0.0.1:8000.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Создаю виртуальное окружение .venv ..."
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        & py -m venv .venv
    } else {
        & python -m venv .venv
    }
}

Write-Host "Проверяю зависимости ..."
& ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --quiet -r requirements.txt

Write-Host ""
Write-Host "  Апертура:  http://127.0.0.1:8000"
Write-Host "  Swagger:   http://127.0.0.1:8000/docs"
Write-Host "  Остановка: Ctrl+C"
Write-Host ""

& ".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
