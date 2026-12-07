#!/usr/bin/env bash
# Tests fuer reine Regeln im Frontend. Kein Testrahmen: esbuild (kommt mit vite)
# buendelt jeden *.test.ts, node:test fuehrt aus. Muster wie fitness/frontend/tests.
set -euo pipefail
hier="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
aus="$(mktemp -d)"
trap 'rm -rf "$aus"' EXIT
for t in "$hier"/*.test.ts; do
  "$hier/../node_modules/.bin/esbuild" "$t" --bundle \
    --platform=node --format=esm --log-level=warning --outfile="$aus/$(basename "$t" .ts).mjs"
done
node --test "$aus"/*.mjs
