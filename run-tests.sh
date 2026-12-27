#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")"

IMAGE="${IMAGE:-lager-lager}"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Image '$IMAGE' fehlt. Erst bauen:  python3 offload.py bau"
  exit 1
fi

# tests MUSS unter /app/tests liegen: die Suite importiert `tests.conftest`.
# --user 0:0 nur fuer den Lauf, die Rechte im Quellbaum bleiben unberuehrt.
docker run --rm --user 0:0 \
  -v "$PWD/tests:/app/tests:ro" \
  -v "$PWD/app:/app/app:ro" \
  -v "$PWD/migrations:/app/migrations:ro" \
  -v "$PWD/werkzeug:/app/werkzeug:ro" \
  -w /app \
  -e PYTHONPATH=/tmp/p:/app \
  "$IMAGE" \
  sh -c 'python -c "import httpx" || { echo "httpx fehlt im Image"; exit 1; }
         pip install -q --no-deps --target /tmp/p -r tests/requirements-test.txt || exit 1
         python -m pytest tests -q -p no:cacheprovider'
RC_PYTEST=$?

echo
echo "--- Typdatei gegen die API ---"
IMAGE="$IMAGE" bash scripts/pruefe-typdatei.sh
RC_TYPEN=$?

echo
if [[ $RC_PYTEST -eq 0 && $RC_TYPEN -eq 0 ]]; then
  echo "Alles gruen."
  exit 0
fi
[[ $RC_PYTEST -ne 0 ]] && echo "Testlauf: rc=$RC_PYTEST"
[[ $RC_TYPEN -ne 0 ]] && echo "Typdatei: rc=$RC_TYPEN (2 = konnte nicht pruefen)"
exit 1
