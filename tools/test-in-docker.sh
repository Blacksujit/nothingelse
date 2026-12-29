#!/bin/bash
# All tests against a real Postgres. Usage: tools/test-in-docker.sh [POSTGRES_VERSION] [PYTHON_VERSION] [pytest args]
set -e
pg=${1:-17}; py=${2:-3.10}; shift $(( $# < 2 ? $# : 2 ))
repo=$(cd "$(dirname "$0")/.." && pwd)
printf 'FROM python:%s-slim\nRUN pip install -q pytest "psycopg[binary]" psycopg2-binary\n' "$py" | docker build -q -t "nothingelse-test:$py" - >/dev/null
trap 'docker rm -f nothingelse_pg >/dev/null 2>&1; docker network rm nothingelse_net >/dev/null 2>&1' EXIT
docker network create nothingelse_net >/dev/null
docker run -d --rm --name nothingelse_pg --network nothingelse_net -e POSTGRES_PASSWORD=pw "postgres:$pg" >/dev/null
for _ in $(seq 60); do docker exec nothingelse_pg pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep 1; done
docker run --rm --network nothingelse_net -v "$repo:/w:ro" -w /w -e PYTHONDONTWRITEBYTECODE=1 \
  -e NOTHINGELSE_PG_URL=postgresql://postgres:pw@nothingelse_pg:5432/postgres \
  "nothingelse-test:$py" python -m pytest -q -p no:cacheprovider --tb=short "$@"
