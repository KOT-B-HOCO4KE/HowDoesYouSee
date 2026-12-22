#!/usr/bin/env bash
# Запуск «Апертуры» в Linux/macOS или Git Bash.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "Создаю виртуальное окружение .venv ..."
  python3 -m venv .venv
fi

echo "Проверяю зависимости ..."
.venv/bin/python -m pip install --disable-pip-version-check --quiet -r requirements.txt

echo ""
echo "  Апертура:  http://127.0.0.1:8000"
echo "  Swagger:   http://127.0.0.1:8000/docs"
echo "  Остановка: Ctrl+C"
echo ""

exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
