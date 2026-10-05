#!/usr/bin/env bash
# Levanta todo lo local de una: Postgres, migraciones, backend :8000 y dashboard :3000.
# Ctrl+C apaga backend y dashboard; Postgres se queda arriba (docker compose stop db para bajarlo).
#   ./dev.sh          # normal
#   ./dev.sh --seed   # además recarga la tienda de prueba Chiconcuac desde catalog.csv
#                     # (borra y vuelve a cargar su catálogo, por eso no va siempre)
set -euo pipefail
cd "$(dirname "$0")"
PY=../venv/bin/python

docker compose up -d db
until docker compose exec -T db pg_isready -U altavision -q; do sleep 1; done

$PY -c "import db; db.migrate()"
if [[ "${1:-}" == "--seed" ]]; then $PY seed_store.py; fi

[ -d dashboard/node_modules ] || (cd dashboard && npm install)

# Al salir (Ctrl+C o si uno se cae) mata a los dos procesos hijos.
trap 'trap - INT TERM EXIT; kill 0' INT TERM EXIT
../venv/bin/uvicorn server:app --reload &   # DEV_AUTH_BYPASS sale de .env
(cd dashboard && npm run dev) &
wait -n   # si uno de los dos truena, apaga todo en vez de dejarlo a medias
