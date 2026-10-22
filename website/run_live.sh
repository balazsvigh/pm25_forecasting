#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "--help" ]]; then
  echo 'Usage: bash website/run_live.sh [--port PORT]'
  echo 'Build and serve the local satellite/live EEA site. Requires Node 22+ and installed pinned hosted dependencies.'
  echo 'PM25_NODE_BIN may name a Node executable. PM25_PORT defaults to 8765.'
  exit 0
fi
if [[ "${1:-}" == "--port" && $# == 2 && "$2" =~ ^[0-9]+$ ]]; then
  export PM25_PORT="$2"
elif [[ $# != 0 ]]; then
  echo 'Invalid arguments; use --help.' >&2; exit 2
fi
cd "$(dirname "${BASH_SOURCE[0]}")/.."
pm25_node="${PM25_NODE_BIN:-}"
if [[ -z "$pm25_node" ]]; then pm25_node="$(command -v node || true)"; fi
if [[ -z "$pm25_node" ]]; then
  for candidate in /tmp/pm25-node/node-*/bin/node; do
    if [[ -x "$candidate" ]]; then pm25_node="$candidate"; break; fi
  done
fi
if [[ -z "$pm25_node" || ! -x "$pm25_node" ]]; then
  echo 'Node 22+ is required. Install Node or set PM25_NODE_BIN to its executable.' >&2; exit 2
fi
if [[ ! -d website/hosted/node_modules/hyparquet || ! -d website/hosted/node_modules/esbuild ]]; then
  echo 'Install the pinned dependencies first: cd website/hosted && npm ci' >&2; exit 2
fi
python3 website/build.py
"$pm25_node" website/hosted/scripts/build.mjs
exec "$pm25_node" website/hosted/scripts/serve.mjs
